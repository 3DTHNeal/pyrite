"""The guide in docs/, as the dashboard's Help serves it, and what the dashboard says about the code it runs.

The pages come from the code folder the dashboard runs from, so they match that code and need no network. Only a page
of docs/ itself is served, by a name made of lower-case letters, digits and hyphens, or the index, README. The page left
over from when the guide was one file, which only says where each part went, is left out.
"""
import re
from typing import Any

from . import __version__, update
from .store import CODE_ROOT

DOCS = CODE_ROOT / "docs"
CHANGELOG = CODE_ROOT / "CHANGELOG.md"
NAME = re.compile(r"README|[a-z0-9][a-z0-9-]{0,60}")
LEFT_OUT = {"operating"}
# A release's heading in CHANGELOG.md, "## [0.1.0] - 2026-11-09". [Unreleased] has no version, so it isn't one.
RELEASE = re.compile(r"^## \[(\d[^\]]*)\](.*)$", re.M)


def _title(text: str, name: str) -> str:
    heading = re.search(r"^#\s+(.+?)\s*#*\s*$", text, re.M)
    return heading.group(1) if heading else name


def _read(name: str) -> str:
    # Only a name the folder lists, so nothing else, such as a device Windows names CON or NUL, is ever opened.
    if not NAME.fullmatch(name) or name in LEFT_OUT or not DOCS.is_dir() or name not in {p.stem for p in DOCS.glob("*.md")}:
        raise KeyError(f"No page of the guide is called {name!r}")
    path = DOCS / f"{name}.md"
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        raise KeyError(f"No page of the guide is called {name!r}") from None


def pages() -> list[dict[str, str]]:
    """Every page, `name` and `title`: the index first, then the pages in the order it links them, then the rest by name."""
    if not DOCS.is_dir():
        return []
    names = sorted(p.stem for p in DOCS.glob("*.md") if NAME.fullmatch(p.stem) and p.stem not in LEFT_OUT)
    order = ["README"] if "README" in names else []
    if order:
        for linked in re.findall(r"\]\(([a-z0-9-]+)\.md(?:#[^)]*)?\)", _read("README")):
            if linked in names and linked not in order:
                order.append(linked)
    order += [n for n in names if n not in order]
    return [{"name": n, "title": _title(_read(n), n)} for n in order]


def page(name: str) -> dict[str, str]:
    """One page, `name`, `title` and its Markdown `text`. KeyError for anything that isn't a page of the guide."""
    text = _read(name)
    return {"name": name, "title": _title(text, name), "text": text}


def latest_release() -> dict[str, str] | None:
    """The newest release in CHANGELOG.md, its `heading` such as "0.1.0 - 2026-11-09" and its Markdown `text`."""
    try:
        text = CHANGELOG.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    found = RELEASE.search(text)
    if not found:
        return None
    following = re.search(r"^## ", text[found.end():], re.M)
    body = text[found.end(): found.end() + following.start() if following else len(text)]
    return {"heading": f"{found.group(1)}{found.group(2)}".strip(), "text": body.strip()}


def about() -> dict[str, Any]:
    """The `version` running, the `commit` the dashboard started on (None outside a git clone), and the `latest`
    release's entry in the changelog."""
    return {"version": __version__, "commit": update.started(), "latest": latest_release()}


def view() -> dict[str, Any]:
    return {"pages": pages(), **about()}

