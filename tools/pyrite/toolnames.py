"""Tools whose names the terms check can't tell apart: "C++" from "C", which it compares with the marks off, and "Go" or "Access" from
the "go" and "access" of a fact that names neither.

A part of the fact check, as figures.py and education.py are. It finds the names a draft gives and whether a source gives the same one,
and checks.tool_warnings says so. It only ever warns: the words are ordinary ones, and a check that blocks can't tell which was meant.
"""
import functools
import re
from collections.abc import Iterable, Iterator
from typing import NamedTuple


class Named(NamedTuple):
    """A tool a line of a draft names that no source does: the name, the line, and what the sources have for it."""
    name: str
    line: str
    held: str


# A name that ends in its marks, with a version after it or not: "C++", "C#", "C++17", "Security+". Not "50+", nor a grade.
_MARKED = re.compile(r"(?<![\w+#.$-])(?P<name>[A-Za-z][A-Za-z0-9]*(?:\+{1,2}|#))(?:\d\d)?(?![\w+#])(?!\s+(?:average|grades?|student|rating)\b)")
_SAME = {"cpp": "c++", "cplusplus": "c++", "csharp": "c#", "c sharp": "c#", "c plus plus": "c++"}
_SPELLED = re.compile(r"\b(?:cpp|cplusplus|csharp|c sharp|c plus plus)\b", re.I)
# C the language, and not a round of funding, a vitamin, a grade or a temperature.
_NO_LANGUAGE = (r"(?<!\bseries )(?<!\bvitamin )(?<!\bclass )(?<!\bgrade )(?<!\btype )(?<!\bhepatitis )(?<!\bplan )"
                r"(?<!\bpart )(?<!\busb )(?<!\b[A-Z] and )(?<!\d )(?<!°)")
_C_HELD = re.compile(rf"{_NO_LANGUAGE}(?<![\w+#.'’-])C(?![\w+#'’-]|\.\w|\s+(?:suite|level|section)\b)", re.I)
_KIND_OF_C = r"(?:(?:embedded|ansi|misra|gnu|modern|bare-metal)\s+)?"
_C_LISTED = re.compile(rf"{_KIND_OF_C}C(?:\s*\([^)]*\))?", re.I)
_C_SAID = re.compile(rf"\b(?:in|with|and)\s+{_KIND_OF_C}{_NO_LANGUAGE}C(?![\w+#/'’-]|\.\w|\s+(?:suite|level|section|major|minor|shares?)\b)")

# The tools with an ordinary word for a name that people list most. It stops here: any other is asked about only where the posting names
# it. "Welding" and "Scheduling" are what they say, and a warning on every capital in a list would teach people to read past them.
WORDS = frozenset({
    "Access", "Angular", "Canvas", "Chef", "Crystal", "Cypress", "Dart", "Electron", "Elm", "Excel", "Express", "Flask", "Go", "Hive", "Inventor",
    "Jest", "Julia", "Linear", "Maya", "Mocha", "Notion", "Outlook", "Publisher", "Puppet", "React", "Ruby", "Rust", "Salt", "Scratch", "Sketch",
    "Slack", "Snowflake", "Spark", "Square", "Swift", "Teams", "Toast", "Unity", "Vault", "Word"})
_MAKER = r"(?:Microsoft|MS|Google|Apple|Adobe|Apache|Autodesk)"
_ITEM = re.compile(rf"(?:{_MAKER}\s+)?(?P<name>[A-Z][a-z]+)(?:lang|\.?js|\.?JS)?(?:\s*\([^)]*\)|\s+v?\d[\w.]*)?")
_IN_PROSE = re.compile(rf"(?:(?<=[a-z0-9,;:/(&] )|(?<=[/(])|(?:(?<=\s)|^){_MAKER}\s+)(?P<name>[A-Z][a-z]+)(?:lang|\.?js|\.?JS)?(?![\w'’-]|\.\w|\s+[A-Z])")
_SPLIT = re.compile(r"\s*(?:[,;|•·/]|\s+and\s+|\s+&\s+|:(?=\s|$))\s*(?![^()]{0,80}\))")
_MARKUP = re.compile(r"\*\*|__|`|^\s*(?:[-*+]|\d+\.)\s+")


def _bare(line: str) -> str:
    return _MARKUP.sub("", line).strip()


def _items(line: str) -> list[str]:
    """The parts of a line that lists things: "**Languages:** C, C++" is Languages, C and C++."""
    return [part.strip(" .") for part in _SPLIT.split(_bare(line)) if part and part.strip(" .")]


@functools.lru_cache(maxsize=16)
def _marked_held(sources: str) -> frozenset[str]:
    return frozenset({m["name"].lower() for m in _MARKED.finditer(sources)} | {_SAME[m[0].lower()] for m in _SPELLED.finditer(sources)})


@functools.lru_cache(maxsize=16)
def _words_held(sources: str) -> frozenset[str]:
    """The names the sources write with a capital where a word wouldn't have one: in a line, or as one of a list."""
    found: set[str] = set()
    for row in sources.splitlines():
        if not row.lstrip().startswith("#"):
            found.update(m["name"] for m in _IN_PROSE.finditer(_bare(row)))
            found.update(m["name"] for part in _items(row) if (m := _ITEM.fullmatch(part)))
    return frozenset(found | ({"Go"} if re.search(r"\bgolang\b", sources, re.I) else set()))


def marked(rows: Iterable[tuple[str, bool]], sources: str) -> Iterator[Named]:
    """Each name a draft gives with marks the sources don't have it with, "C++" where they have C, and C itself where they have only C++ or
    C#: in a list, `rows` saying which lines are one, or after "in", "with" or "and"."""
    held = _marked_held(sources)
    family = [name for name, given in (("C", bool(_C_HELD.search(sources))), ("C++", "c++" in held), ("C#", "c#" in held)) if given]
    for row, listed in rows:
        line = _bare(row)
        for m in _MARKED.finditer(line):
            if (name := m["name"]).lower() not in held:
                base = name.rstrip("+#")
                alone = re.search(rf"(?<![\w+#]){re.escape(base)}(?![\w+#])", sources) if len(base) > 1 else None
                yield Named(name, line, " and ".join(family) if name[0] in "Cc" and len(base) == 1 else alone[0] if alone else "")
        if family and "C" not in family and (_C_SAID.search(line) or listed and any(map(_C_LISTED.fullmatch, _items(line)))):
            yield Named("C", line, " and ".join(family))


def _in_a_name(line: str, at: int) -> bool:
    """Whether the word at `at` follows another with a capital, as in "GitHub Actions" or "Synthetic Data Generation"."""
    before = re.search(r"([\w'’-]+)\s+$", line[max(0, at - 40):at])
    return bool(before and before[1][0].isupper())


def worded(rows: Iterable[tuple[str, bool]], sources: str, posting: str) -> Iterator[Named]:
    """Each tool with an ordinary word for a name that a draft gives and the sources have only as the word. It's one of WORDS, or one that
    `posting` names in a sentence, always with a capital. Nothing is given for a letter's, which names the employer's teams too."""
    held = _words_held(sources)
    words = frozenset(re.findall(r"(?<![\w-])[a-z]+(?![\w])", sources))
    asked = frozenset(re.findall(r"(?<=[a-z] )([A-Z][a-z]{3,})(?![\w'’-]|\s+[A-Z])", posting)) - {
        word.capitalize() for word in re.findall(r"(?<![\w-])[a-z]+(?![\w])", posting)}
    for row, listed in rows:
        line = _bare(row)
        named = [m["name"] for part in _items(line) if (m := _ITEM.fullmatch(part))] if listed else [
            m["name"] for m in _IN_PROSE.finditer(line) if m["name"] in WORDS or not _in_a_name(line, m.start("name"))]
        for name in dict.fromkeys(named):
            if name not in held and name.lower() in words and (name in WORDS or name in asked):
                yield Named(name, line, name.lower())
