"""Every function the page's scripts call exists.

The scripts share one global scope, and nothing else reads their names. One branch removed a function while another
still called it, git saw no conflict, and I applied was refused without a word (#708). So every plain `name(...)` in
static/ has to be declared in one of the scripts or be the browser's own.

It errs quiet: a name declared anywhere, a parameter or a local included, counts as declared everywhere, and a function
passed by name without being called isn't looked at.
"""
import re
import unittest

import support  # noqa: F401  First, before anything from pyrite.

from pyrite import server

NAME = r"[A-Za-z_$][\w$]*"


def _names(text: str) -> frozenset[str]:
    return frozenset(text.split())


KEYWORDS = _names(
    "if for while switch catch function return typeof await async of in do else new case void delete throw yield super "
    "import class constructor get set")
# What a / after opens a pattern rather than divides.
BEFORE_A_PATTERN = _names("return typeof case in of do else void delete throw await yield new")
BROWSER = _names("""
    AbortController Array Blob Boolean CSS Date Error Event EventSource FileReader FormData IntersectionObserver Intl JSON Map
    Math MutationObserver Node Number Object Promise RegExp ResizeObserver Set String TextEncoder TypeError URL
    URLSearchParams WeakMap alert atob btoa cancelAnimationFrame clearInterval clearTimeout confirm decodeURIComponent
    encodeURIComponent fetch getComputedStyle isNaN matchMedia parseFloat parseInt prompt queueMicrotask
    requestAnimationFrame scrollTo setInterval setTimeout structuredClone""")


def _past_pattern(text: str, at: int) -> int:
    """Where a regular expression that opens at `at` ends, its flags included."""
    at, in_class = at + 1, False
    while text[at] != "/" or in_class:
        if text[at] == "\\":
            at += 1
        elif text[at] in "[]":
            in_class = text[at] == "["
        at += 1
    at += 1
    while text[at:at + 1].isalpha():
        at += 1
    return at


def bare(text: str) -> str:
    """A script with its comments, strings and patterns blanked, its line breaks kept, and what's in a template's ${}
    kept as code in brackets."""
    out: list[str] = []
    inside: list[int | None] = []  # None in a template's text, or how many braces are open in its ${}.
    at = 0
    while at < len(text):
        c, two = text[at], text[at:at + 2]
        if inside and inside[-1] is None:
            if two == "${":
                inside.append(0)
                out.append(" (")
            elif c == "`":
                inside.pop()
                out.append('""')
            elif c == "\n":
                out.append(c)
            at += 2 if c == "\\" or two == "${" else 1
        elif two == "//":
            end = text.find("\n", at)
            at = len(text) if end < 0 else end
        elif two == "/*":
            end = text.index("*/", at) + 2
            out.append("\n" * text.count("\n", at, end))
            at = end
        elif c in "\"'":
            at += 1
            while text[at] != c:
                at += 2 if text[at] == "\\" else 1
            out.append('""')
            at += 1
        elif c == "`":
            inside.append(None)
            at += 1
        elif c == "/" and _opens_pattern("".join(out[-40:])):
            out.append('""')
            at = _past_pattern(text, at)
        elif c == "}" and inside and inside[-1] == 0:
            inside.pop()
            out.append(")")
            at += 1
        else:
            if inside and c in "{}":
                inside[-1] = (inside[-1] or 0) + (1 if c == "{" else -1)
            out.append(c)
            at += 1
    return "".join(out)


def _opens_pattern(before: str) -> bool:
    last = re.search(r"([\w$]+|\S)\s*$", before)
    return not last or last[1] in BEFORE_A_PATTERN or not re.match(r"[\w$)\]\"]", last[1][-1])


def declared(code: str) -> set[str]:
    names = set(re.findall(rf"\b(?:function\*?|class)\s+({NAME})", code)) | set(re.findall(rf"({NAME})\s*=>", code))
    for left in re.findall(r"\b(?:const|let|var)\s+([^=;]+?)(?==|;|\bof\b|\bin\b)", code):
        names.update(re.findall(NAME, left))
    for params in re.findall(r"\(([^()]*(?:\([^()]*\)[^()]*)*)\)\s*(?:=>|\{)", code):
        names.update(re.findall(NAME, re.sub(r"=\s*[^,]+", "", params)))
    return names


def missing(scripts: dict[str, str]) -> list[str]:
    """Each call of a name no script declares, as "file:line name"."""
    code = {name: bare(text) for name, text in scripts.items()}
    known = KEYWORDS | BROWSER | set().union(*map(declared, code.values()))
    found = []
    for name, text in code.items():
        for call in re.finditer(rf"(?<![\w$.])({NAME})\s*\(", text):
            if call[1] in known:
                continue
            at, depth = call.end(), 1
            while depth and at < len(text):
                depth += {"(": 1, ")": -1}.get(text[at], 0)
                at += 1
            if not re.match(r"\s*\{", text[at:at + 80]):  # A method, as in {name() {...}}.
                found.append(f"{name}:{text.count(chr(10), 0, call.start()) + 1} {call[1]}")
    return found


class PageNames(unittest.TestCase):
    def test_every_function_the_page_calls_is_declared(self):
        scripts = {path.relative_to(server.STATIC).as_posix(): path.read_text(encoding="utf-8")
                   for path in sorted(server.STATIC.rglob("*.js"))}
        self.assertIn("app.js", scripts)
        self.assertEqual(missing(scripts), [])

    def test_a_call_of_a_removed_function_is_found_wherever_it_stands(self):
        for line in ("gone(job);", "say(`Checked. ${gone(job)}`);", "const said = job ? gone(job) : '';", "x => gone(x)",
                     "say(`${a ? `${gone(b)}` : ''}`);", "if (/[/(]/.test(x)) gone();"):
            with self.subTest(line=line):
                self.assertEqual(missing({"a.js": f"const say = (x) => x;\n{line}\n"}), ["a.js:2 gone"])

    def test_what_only_looks_like_a_call_isnt_one(self):
        for line in ("// gone(job)", "/* gone(job) */", "say('gone(job)');", "say(`gone(job)`);", "/gone(job)/.test(x);", "x.gone(job);",
                     "const gone = 1; gone(job);", "const o = { gone(job) { return job; } };", "function f(gone) { gone(); }"):
            with self.subTest(line=line):
                self.assertEqual(missing({"a.js": f"const say = (x) => x;\n{line}\n"}), [])


if __name__ == "__main__":
    unittest.main()
