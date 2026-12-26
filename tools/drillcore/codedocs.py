"""Documentation about a code base, checked against the code. A doc an assistant wrote for existing code names
functions, signatures, defaults, return types, files and flags, and each of those can be held to what the code says.

The doc is the draft and the code is its source. Each specific the doc writes in code (inline `code` or a fenced block)
is read as a claim and judged against what `codefacts` read from the code:

- a name (`average`, `orebody.grading.load`) must be something the code defines, or a word it uses;
- a signature (`average(values, weights=None) -> float`) must match the function's parameters, their order, kinds,
  defaults and annotations, and its return type; one written with values (`Sample("A1", depth=3)`) must be a call the
  function accepts;
- a constant written with its value (`MAX_SAMPLES = 500`) must have that value;
- a path (`orebody/grading.py`, `config/`) must be in the tree, and a flag (`--min-grade`) one an `add_argument` names;
- prose that ties a value to one of those: "`--min-grade` defaults to `0.5`", "`average` returns a `float`",
  "`Sample.grade` raises `ValueError`";
- a Python example's imports and calls, and a shell example's flags.

Nothing in the doc or the code is run: both are parsed. What the code does when it runs, beyond what its source states,
isn't judged, and neither is a block in a language other than Python or a shell.
"""
import argparse
import ast
import builtins
import csv
import keyword
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from . import codefacts
from .codefacts import Code, Signature, Symbol
from .sourcedb import shown

PASS, WARN, FAIL = "pass", "warn", "fail"
# A span or line longer than these isn't read as a claim or as prose, so a hostile doc can't make reading it cost much.
LONGEST_SPAN = 1000
LONGEST_LINE = 4000
# A word that denies what follows it in the clause: "never raises", "no longer defaults to".
DENIAL = re.compile(r"\b(?:not|never|no\s+longer|doesn['’]t|don['’]t|won['’]t|isn['’]t|can['’]?not|can['’]t|neither|nor)\b", re.I)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([\w+-]*)")
SPAN = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)")
HEADING = re.compile(r"^ {0,3}#{1,6}\s")
IDENTIFIER = r"[A-Za-z_]\w*"
DOTTED = re.compile(rf"{IDENTIFIER}(?:\.{IDENTIFIER})*")
CALL = re.compile(rf"(?P<name>{IDENTIFIER}(?:\.{IDENTIFIER})*)\s*(?P<params>\(.*\))\s*(?:->\s*(?P<returns>.+))?", re.S)
ASSIGNED = re.compile(rf"(?P<name>{IDENTIFIER}(?:\.{IDENTIFIER})*)\s*(?::\s*[^=]+?)?\s*=(?!=)\s*(?P<value>.+)", re.S)
FLAG = re.compile(r"(?P<flag>--?[A-Za-z][\w-]*)(?:[ =].*)?", re.S)
FLAG_IN_SHELL = re.compile(r"(?<![\w./=-])(--[A-Za-z][\w-]*|-[A-Za-z])(?![\w-])")
EXTENSIONS = ("py", "pyi", "md", "rst", "txt", "toml", "cfg", "ini", "json", "yaml", "yml", "csv", "sh", "ps1", "js",
              "ts", "html", "css", "lock", "sql", "xml")
PATH = re.compile(rf"(?:\.{{0,2}}/)?[\w.-]+(?:/[\w.-]+)+/?|[\w.-]+/|[\w.-]*\.(?:{'|'.join(EXTENSIONS)})")
# A first part of a path that names a web host, not a folder: www.sec.gov/Archives/.
HOST = re.compile(r"(?:www\.)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}")
PYTHON = frozenset({"python", "py", "python3", "pycon", "pyi"})
SHELL = frozenset({"bash", "sh", "shell", "console", "zsh", "powershell", "ps1", "pwsh", "cmd", "bat", "terminal"})
# Programs a shell example runs that aren't the code being documented, so their flags aren't the code's.
OTHER_PROGRAMS = frozenset({"pip", "pip3", "git", "gh", "cd", "ls", "dir", "cp", "mv", "rm", "mkdir", "cat", "echo",
                            "export", "set", "source", "npm", "npx", "yarn", "docker", "curl", "wget", "brew", "apt",
                            "apt-get", "sudo", "uv", "pipx", "conda", "make", "chmod", "tar", "grep", "find", "type",
                            "where", "which", "code", "open", "start", "setx", "Set-Location", "New-Item"})
# Words after a name that tie a value to it in prose.
DEFAULTS = re.compile(r"\(?\bdefault(?:s|ing)?\b(?:\s+(?:value\s+)?(?:to|is|of))?\s*[:=]?\s*"
                      r"(?:`(?P<span>[^`]+)`|(?P<word>[^\s,;)`]+?))(?=[.,;)]*(?:\s|$))")
RETURNS = re.compile(r"\breturns?\b(?:\s+(?:a|an|the))?\s+`(?P<value>[^`]+)`")
RAISES = re.compile(r"\braises?\b(?:\s+(?:a|an|the))?\s+`(?P<value>[^`]+)`")
SENTENCE_END = re.compile(r"[.!?](?:\s|$)")
BUILTIN_NAMES = frozenset(dir(builtins)) | frozenset(keyword.kwlist) | frozenset(keyword.softkwlist)
STANDARD = frozenset(sys.stdlib_module_names)
TYPING_ALIASES = {"List": "list", "Dict": "dict", "Tuple": "tuple", "Set": "set", "FrozenSet": "frozenset", "Type": "type"}


@dataclass(frozen=True)
class Finding:
    line: int
    status: str
    claim: str
    message: str


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    # The blocks that weren't judged, each as "line N: why".
    not_judged: list[str] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for f in self.findings if f.status == status)


# Values and annotations ------------------------------------------------------------------------------------------


def _expression(text: str) -> ast.expr | None:
    try:
        return ast.parse(text.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


class _Typing(ast.NodeTransformer):
    """An annotation as one spelling: Optional[X] is X | None, Union[X, Y] is X | Y, List is list, typing.X is X, and
    a quoted annotation is what it quotes."""

    def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
        if isinstance(node.value, ast.Name) and node.value.id in ("typing", "t"):
            return ast.Name(TYPING_ALIASES.get(node.attr, node.attr))
        return self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> ast.AST:
        return ast.Name(TYPING_ALIASES.get(node.id, node.id))

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if isinstance(node.value, str) and (inner := _expression(node.value)) is not None:
            return self.visit(inner)
        return node

    def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        name = ast.unparse(node.value)
        members = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
        if name == "Optional" and len(members) == 1:
            return ast.BinOp(members[0], ast.BitOr(), ast.Constant(None))
        if name == "Union" and members:
            joined = members[0]
            for member in members[1:]:
                joined = ast.BinOp(joined, ast.BitOr(), member)
            return joined
        return node


def _annotation(text: str) -> str:
    parsed = _expression(text)
    if parsed is not None:
        try:
            return ast.unparse(_Typing().visit(parsed))
        except (RecursionError, MemoryError):
            pass
    return " ".join(text.split())


def same_annotation(doc: str, code: str) -> bool:
    return _annotation(doc) == _annotation(code)


def _literal(text: str) -> tuple[bool, object]:
    try:
        return True, ast.literal_eval(text.strip())
    except (SyntaxError, ValueError, TypeError, RecursionError, MemoryError):
        return False, None


def folded(text: str) -> tuple[bool, object]:
    """A literal, or arithmetic on number literals as a constant is often written (2 * 1024 * 1024), worked out. Powers
    are kept small, so a value can't be made to cost much to work out."""
    tree = _expression(text)

    def value(node: ast.expr) -> int | float:
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return int(node.value)
        if isinstance(node, ast.Constant) and type(node.value) is float:
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
            inner = value(node.operand)
            return -inner if isinstance(node.op, ast.USub) else inner
        if isinstance(node, ast.BinOp):
            left, right = value(node.left), value(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.FloorDiv):
                return left // right
            if isinstance(node.op, ast.Pow) and abs(right) <= 64 and abs(left) <= 2 ** 32:
                return left ** right
        raise ValueError("not arithmetic on numbers")

    if tree is not None and not isinstance(tree, ast.Constant):
        try:
            return True, value(tree)
        except (ValueError, ZeroDivisionError, OverflowError, RecursionError):
            pass
    return _literal(text)


def same_value(doc: str, code_value: str, code: Code | None = None) -> bool:
    """Whether a value the doc writes is the one the code writes: the same expression, the same literal, a string
    written without its quotes, or the value of the constant the code names."""
    try:
        return _same_value(doc.strip(), code_value, code)
    except (RecursionError, MemoryError):
        return False


def _same_value(doc: str, code_value: str, code: Code | None) -> bool:
    doc_tree, code_tree = _expression(doc), _expression(code_value)
    if doc_tree is not None and code_tree is not None and ast.dump(doc_tree) == ast.dump(code_tree):
        return True
    (doc_ok, doc_literal), (code_ok, code_literal) = folded(doc), folded(code_value)
    numbers = all(type(v) in (int, float) for v in (doc_literal, code_literal))
    if code_ok and doc_ok and (type(doc_literal) is type(code_literal) or numbers) and doc_literal == code_literal:
        return True
    # A string the doc writes without its quotes, as prose does: defaults to g/t. A number written bare is a number.
    if code_ok and isinstance(code_literal, str) and doc == code_literal and not (doc_ok and not isinstance(doc_literal, str)):
        return True
    if code is not None and isinstance(code_tree, ast.Name | ast.Attribute):
        for constant in code.lookup(ast.unparse(code_tree)):
            if constant.kind == "constant" and constant.value is not None and same_value(doc, constant.value):
                return True
    return False


# Judging one claim -------------------------------------------------------------------------------------------------


def _callable(code: Code, name: str) -> list[Symbol]:
    return [s for s in code.lookup(name) if s.kind in ("function", "method", "class")]


def _standard(name: str) -> bool:
    return name.split(".")[0] in STANDARD


def judge_name(code: Code, name: str) -> tuple[str, str]:
    """A name the doc writes: something the code defines, a word the code uses, or something built in."""
    found = code.lookup(name)
    if found:
        return PASS, f"{found[0].kind} at {found[0].file}:{found[0].line}"
    if "." not in name:
        if name in BUILTIN_NAMES or name in STANDARD:
            return PASS, "built into Python"
        if name in code.identifiers or name in code.strings:
            return PASS, "a name or string the code uses"
        if name in code.string_words:
            return WARN, "the code writes this only inside a longer string, such as a query or a message"
        return WARN, "the code never writes this name or string"
    if _standard(name) and not code.lookup(name.split(".")[0]):
        return PASS, "in Python's standard library"
    last = name.rsplit(".", 1)[1]
    if last not in code.identifiers and last not in code.strings:
        return FAIL, f"nothing in the code is called {last}"
    return WARN, "the code uses each part of this name, but defines nothing at this dotted path"


def _signature_problems(code: Code, doc: Signature, code_sig: Signature) -> list[str]:
    problems: list[str] = []
    by_name = {p.name: (index, p) for index, p in enumerate(code_sig.params)}
    var = {p.kind: p for p in code_sig.params if p.kind in ("var_positional", "var_keyword")}
    last = -1
    named: set[str] = set()
    for param in doc.params:
        if param.kind in var and param.name not in by_name:
            index, actual = next((i, p) for i, p in enumerate(code_sig.params) if p.kind == param.kind)
        elif param.name in by_name:
            index, actual = by_name[param.name]
        else:
            problems.append(f"has no parameter {param.name}")
            continue
        named.add(actual.name)
        if index < last:
            problems.append(f"takes {param.name} before the parameters written ahead of it")
        last = max(last, index)
        if actual.kind != param.kind and {actual.kind, param.kind} != {"positional", "positional_only"}:
            problems.append(f"{param.name} is {actual.kind.replace('_', '-')}, not {param.kind.replace('_', '-')}")
        if param.default is not None:
            if actual.default is None:
                problems.append(f"{param.name} has no default")
            elif not same_value(param.default, actual.default, code):
                problems.append(f"{param.name} defaults to {actual.default}, not {param.default}")
        if param.annotation is not None and actual.annotation is not None and not same_annotation(param.annotation, actual.annotation):
            problems.append(f"{param.name} is annotated {actual.annotation}, not {param.annotation}")
    for actual in code_sig.params:
        if actual.name not in named and actual.default is None and actual.kind not in ("var_positional", "var_keyword"):
            problems.append(f"needs {actual.name}, which has no default and the doc leaves out")
    if doc.returns is not None:
        if code_sig.returns is None:
            problems.append("has no return annotation to hold the return type to")
        elif not same_annotation(doc.returns, code_sig.returns):
            problems.append(f"returns {code_sig.returns}, not {doc.returns}")
    return problems


def _call_problems(code: Code, call: ast.Call, code_sig: Signature) -> list[str]:
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        return []
    params = code_sig.params
    positional = [p for p in params if p.kind in ("positional_only", "positional")]
    problems: list[str] = []
    if len(call.args) > len(positional) and not any(p.kind == "var_positional" for p in params):
        problems.append(f"takes at most {len(positional)} positional argument{'' if len(positional) == 1 else 's'}, "
                        f"not {len(call.args)}")
    given = {p.name for p in positional[:len(call.args)]}
    keywords = {p.name for p in params if p.kind in ("positional", "keyword_only")}
    for word in call.keywords:
        if word.arg is None:
            continue
        if word.arg in given:
            problems.append(f"gets {word.arg} twice, by position and by keyword")
        elif word.arg in keywords:
            given.add(word.arg)
        elif not any(p.kind == "var_keyword" for p in params):
            problems.append(f"has no parameter {word.arg} to pass by keyword")
    for param in params:
        if param.default is None and param.kind in ("positional_only", "positional", "keyword_only") and param.name not in given:
            problems.append(f"needs {param.name}, which isn't passed")
    return problems


def _best(candidates: list[Symbol], problems_of: Callable[[Signature], list[str]]) -> tuple[str, str]:
    """The verdict against the definition the claim fits best. When the name is ambiguous, defined in more than one
    place, and the claim fits one but not another, it's a warning naming both: the doc may mean either."""
    judged = [(problems_of(s.signature), s) for s in candidates if s.signature is not None]
    if not judged:
        return WARN, "the code defines it, but not how it's called"
    problems, symbol = min(judged, key=lambda pair: len(pair[0]))
    where = f"{symbol.name} at {symbol.file}:{symbol.line}"
    if problems:
        return FAIL, f"{where} " + "; ".join(problems)
    others = [s for found, s in judged if found and s.name != symbol.name]
    if others:
        return WARN, f"fits {where}, but not {others[0].name} at {others[0].file}:{others[0].line}, also of that name"
    return PASS, where


def judge_signature(code: Code, text: str) -> tuple[str, str] | None:
    """A signature or a call written inline: `average(values, weights=None) -> float`, `Sample("A1", depth=3)`."""
    matched = CALL.fullmatch(text.strip())
    if not matched:
        return None
    name = matched["name"]
    candidates = _callable(code, name)
    if not candidates:
        if _standard(name) or name in BUILTIN_NAMES:
            return PASS, "in Python's standard library"
        if name in code.strings:
            return WARN, f"the code defines no Python function {name}, but names it as a string, as a formula or command"
        return FAIL, f"the code defines no function or class {name}"
    returns = f" -> {matched['returns']}" if matched["returns"] else ""
    as_def: Signature | None = None
    try:
        tree = ast.parse(f"def _{matched['params']}{returns}: pass")
        function = tree.body[0]
        assert isinstance(function, ast.FunctionDef)
        as_def = codefacts.signature_of(function)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        as_def = None
    if as_def is not None:
        params = tuple(p for p in as_def.params if p.name not in ("self", "cls") or p is not as_def.params[0])
        as_def = Signature(params, as_def.returns)
        # Bare names in brackets are a signature, even one naming a parameter the code lacks.
        reading = as_def
        return _best(candidates, lambda sig: _signature_problems(code, reading, sig))
    call = _expression(f"{name}{matched['params']}")
    if isinstance(call, ast.Call):
        written = matched["returns"]

        def problems(sig: Signature) -> list[str]:
            found = _call_problems(code, call, sig)
            if written and sig.returns is None:
                found.append("has no return annotation to hold the return type to")
            elif written and sig.returns and not same_annotation(written, sig.returns):
                found.append(f"returns {sig.returns}, not {written}")
            return found
        return _best(candidates, problems)
    return None


def judge_constant(code: Code, name: str, value: str) -> tuple[str, str]:
    constants = [s for s in code.lookup(name) if s.kind in ("constant", "variable")]
    if not constants:
        return FAIL, f"the code sets no constant {name}"
    for constant in constants:
        if constant.value is not None and same_value(value, constant.value, code):
            return PASS, f"{constant.file}:{constant.line}"
    shown_as = constants[0]
    return FAIL, f"{shown_as.file}:{shown_as.line} sets it to {shown_as.value}"


def judge_path(code: Code, text: str) -> tuple[str, str] | None:
    """A path the doc names: in the tree, or one the code itself names, as a file it reads or writes at run time.
    None for a path that isn't the code's to judge: a web address, or a tooling folder such as .venv."""
    path = text.strip()
    while path.startswith("./"):
        path = path[2:]
    parts = [part for part in path.split("/") if part]
    if not parts:
        return None
    if path.startswith(("/", "~")) or ".." in parts:
        return FAIL, "a path outside the code"
    first = parts[0]
    if first in codefacts.SKIPPED or ("/" in path and HOST.fullmatch(first) and not _has_extension(first)):
        return None
    if path.endswith("/") and path.rstrip("/") in code.dirs:
        return PASS, "a folder in the code"
    if not path.endswith("/") and (path in code.files or path in code.dirs):
        return PASS, "in the code"
    if "/" not in path.rstrip("/") and (path in code.basenames or path.rstrip("/") in code.dirs):
        return PASS, "a file of that name is in the code"
    if all(part in code.strings or part in code.identifiers for part in parts) or path.rstrip("/") in code.strings:
        return PASS, "not in the tree, but the code names it, as a path it uses when it runs"
    return FAIL, "no such " + ("folder" if path.endswith("/") else "file") + " in the code, and the code doesn't name it"


def _has_extension(name: str) -> bool:
    return "." in name and name.rsplit(".", 1)[1] in EXTENSIONS


def judge_flag(code: Code, flag: str) -> tuple[str, str]:
    found = code.flags.get(flag)
    if found:
        return PASS, f"{found.file}:{found.line}"
    if flag in ("-h", "--help") and "ArgumentParser" in code.identifiers:
        return PASS, "argparse adds it to every parser"
    return FAIL, "no add_argument call names this flag"


# Reading the doc ---------------------------------------------------------------------------------------------------


@dataclass
class _Reader:
    code: Code
    report: Report = field(default_factory=Report)
    # The function, method or class named last in this section, which a parameter named after it belongs to.
    subject: list[Symbol] = field(default_factory=list)
    # Each function, method or class named in this section so far, latest last.
    named: list[list[Symbol]] = field(default_factory=list)

    def add(self, line: int, verdict: tuple[str, str], claim: str) -> None:
        status, message = verdict
        self.report.findings.append(Finding(line, status, claim, message))

    def span(self, line: int, text: str) -> None:
        """One inline code span."""
        text = text.strip()
        if not text or "\n" in text or len(text) > LONGEST_SPAN:
            return
        assigned = ASSIGNED.fullmatch(text)
        if assigned and codefacts.CONSTANT.fullmatch(assigned["name"].rsplit(".", 1)[-1]):
            self.add(line, judge_constant(self.code, assigned["name"], assigned["value"]), text)
            return
        if flag := FLAG.fullmatch(text):
            self.add(line, judge_flag(self.code, flag["flag"]), text)
            return
        if CALL.fullmatch(text):
            verdict = judge_signature(self.code, text)
            if verdict is not None:
                self.add(line, verdict, text)
                self._remember(CALL.fullmatch(text)["name"])  # type: ignore[index]
            return
        if PATH.fullmatch(text) and ("/" in text or self._is_file(text)):
            verdict = judge_path(self.code, text)
            if verdict is not None:
                self.add(line, verdict, text)
            return
        if DOTTED.fullmatch(text):
            self.add(line, judge_name(self.code, text), text)
            self._remember(text)

    def _is_file(self, text: str) -> bool:
        return _has_extension(text) and not self.code.lookup(text)

    def _remember(self, name: str) -> None:
        found = _callable(self.code, name)
        if found:
            self.subject = found
            self.named.append(found)

    def prose(self, number: int, line: str) -> None:
        """Values tied to a name in prose: defaults, return types and exceptions raised. A clause that denies one
        ("never raises", "no longer defaults to") is a warning, since what it says the code doesn't do isn't judged."""
        if len(line) > LONGEST_LINE:
            return
        found: list[tuple[int, str, str, Callable[[int, str, str], None]]] = []
        for matched in DEFAULTS.finditer(line):
            found.append((matched.start(), "defaults to", (matched["span"] or matched["word"] or "").strip(), self._default))
        judges: tuple[tuple[str, re.Pattern[str], Callable[[int, str, str], None]], ...] = (
            ("returns", RETURNS, self._returns), ("raises", RAISES, self._raises))
        for verb, pattern, judge in judges:
            for matched in pattern.finditer(line):
                found.append((matched.start(), verb, matched["value"].strip(), judge))
        for at, verb, value, judge in sorted(found, key=lambda item: item[0]):
            subject, clause = self._name_before(line, at)
            if not subject or not value:
                continue
            if DENIAL.search(clause):
                self.add(number, (WARN, "the sentence says the code doesn't do this, which isn't judged"),
                         f"{subject} {verb} {value}")
                continue
            judge(number, subject, value)

    @staticmethod
    def _name_before(line: str, at: int) -> tuple[str | None, str]:
        """The last code span before a place in the line, in the same sentence, with what's between them. A span
        written as a call, `average(values)`, names the function."""
        before = line[max(0, at - LONGEST_SPAN * 2):at]
        ends = [m.end() for m in SENTENCE_END.finditer(before)]
        sentence = before[ends[-1]:] if ends else before
        spans = list(SPAN.finditer(sentence))
        if not spans:
            return None, ""
        text = spans[-1].group(2).strip()
        call = CALL.fullmatch(text)
        return (call["name"] if call else text), sentence[spans[-1].end():]

    def _default(self, line: int, subject: str, value: str) -> None:
        if FLAG.fullmatch(subject):
            flag = FLAG.fullmatch(subject)["flag"]  # type: ignore[index]
            found = self.code.flags.get(flag)
            claim = f"{flag} defaults to {value}"
            if found is None:
                return  # The flag itself is judged as a span.
            if found.default is None:
                self.add(line, (FAIL, f"{found.file}:{found.line} gives it no default"), claim)
            else:
                ok = same_value(value, found.default, self.code)
                self.add(line, (PASS, f"{found.file}:{found.line}") if ok else
                         (FAIL, f"{found.file}:{found.line} defaults it to {found.default}"), claim)
            return
        constants = [s for s in self.code.lookup(subject) if s.kind == "constant"]
        if constants:
            self.add(line, judge_constant(self.code, subject, value), f"{subject} defaults to {value}")
            return
        if not re.fullmatch(IDENTIFIER, subject):
            return
        owners: list[Symbol] = []
        for named in reversed(self.named):
            owners = [s for s in named if s.signature and any(p.name == subject for p in s.signature.params)]
            if owners:
                break
        claim = f"{owners[0].name.rsplit('.', 1)[-1]}: {subject} defaults to {value}" if owners else f"{subject} defaults to {value}"
        if not owners:
            anywhere = any(s.signature and any(p.name == subject for p in s.signature.params)
                           for found in self.code.symbols.values() for s in found)
            if anywhere:
                self.add(line, (WARN, "no function named before it in this section has a parameter of that name"), claim)
            return
        for owner in owners:
            param = next(p for p in owner.signature.params if p.name == subject)  # type: ignore[union-attr]
            if param.default is not None and same_value(value, param.default, self.code):
                self.add(line, (PASS, f"{owner.name} at {owner.file}:{owner.line}"), claim)
                return
        owner = owners[0]
        param = next(p for p in owner.signature.params if p.name == subject)  # type: ignore[union-attr]
        said = f"defaults it to {param.default}" if param.default is not None else "gives it no default"
        self.add(line, (FAIL, f"{owner.name} at {owner.file}:{owner.line} {said}"), claim)

    def _returns(self, line: int, subject: str, value: str) -> None:
        functions = [s for s in _callable(self.code, subject) if s.kind != "class" and s.signature]
        if not functions:
            return
        claim = f"{subject} returns {value}"
        annotated = [s for s in functions if s.signature and s.signature.returns]
        if not annotated:
            self.add(line, (WARN, "it has no return annotation to hold this to"), claim)
            return
        for function in annotated:
            returns = _annotation(function.signature.returns or "")  # type: ignore[union-attr]
            if returns == _annotation(value) or returns.split("[", 1)[0] == _annotation(value):
                self.add(line, (PASS, f"{function.file}:{function.line}"), claim)
                return
        function = annotated[0]
        self.add(line, (FAIL, f"{function.file}:{function.line} returns {function.signature.returns}"), claim)  # type: ignore[union-attr]

    def _raises(self, line: int, subject: str, value: str) -> None:
        functions = [s for s in _callable(self.code, subject) if s.kind != "class"]
        if not functions:
            return
        claim = f"{subject} raises {value}"
        if any(value in s.raises for s in functions):
            self.add(line, (PASS, f"{functions[0].file}:{functions[0].line}"), claim)
        else:
            self.add(line, (WARN, "its own body raises no such exception; one it calls may"), claim)

    # Fenced blocks -------------------------------------------------------------------------------------------------

    def block(self, start: int, language: str, lines: list[str]) -> None:
        language = language.lower()
        if language in PYTHON:
            self.python(start, lines)
        elif language in SHELL:
            self.shell(start, lines)
        else:
            self.report.not_judged.append(f"line {start}: a block in {language or 'no named language'}")

    def python(self, start: int, lines: list[str]) -> None:
        source_lines = []
        for line in lines:
            stripped = line.lstrip()
            if stripped.startswith((">>> ", "... ")) or stripped in (">>>", "..."):
                source_lines.append(stripped[4:])
            elif any(other.lstrip().startswith(">>>") for other in lines):
                source_lines.append("")  # Output in a session example.
            else:
                source_lines.append(line)
        source = "\n".join(source_lines)
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            self.report.not_judged.append(f"line {start}: a Python block that doesn't parse")
            return

        def ours(module: str) -> bool:
            return any(s.kind == "module" for s in self.code.lookup(module.split(".")[0]))
        aliases: dict[str, str] = {}
        for node in ast.walk(tree):
            at = start + getattr(node, "lineno", 1)
            if isinstance(node, ast.ImportFrom) and node.module and not node.level:
                if not ours(node.module):
                    continue
                for alias in node.names:
                    claim = f"from {node.module} import {alias.name}"
                    full = f"{node.module}.{alias.name}"
                    if alias.name == "*" or self.code.lookup(full):
                        self.add(at, (PASS, "in the code"), claim)
                        aliases[alias.asname or alias.name] = full
                    elif not self.code.lookup(node.module):
                        self.add(at, (FAIL, f"the code has no module {node.module}"), claim)
                    else:
                        self.add(at, (FAIL, f"{node.module} defines no {alias.name}"), claim)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if not ours(alias.name):
                        continue
                    claim = f"import {alias.name}"
                    ok = bool(self.code.lookup(alias.name))
                    self.add(at, (PASS, "in the code") if ok else (FAIL, f"the code has no module {alias.name}"), claim)
                    if alias.asname:
                        aliases[alias.asname] = alias.name
                    else:
                        root = alias.name.split(".")[0]
                        aliases[root] = root
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = self._called(node.func, aliases)
            if name is None:
                continue
            candidates = _callable(self.code, name)
            if not candidates:
                continue
            claim = ast.get_source_segment(source, node) or ast.unparse(node)
            self.add(start + node.lineno, _best(candidates, partial(_call_problems, self.code, node)), claim)

    def _called(self, func: ast.expr, aliases: dict[str, str]) -> str | None:
        """The dotted name a call in an example calls, through the names its imports bound, or None when it calls
        something an example can't be traced to, such as a method of a value."""
        parts: list[str] = []
        while isinstance(func, ast.Attribute):
            parts.append(func.attr)
            func = func.value
        if not isinstance(func, ast.Name):
            return None
        root = aliases.get(func.id)
        if root is None:
            if parts or func.id in BUILTIN_NAMES:
                return None
            root = func.id
        return ".".join([root, *reversed(parts)])

    def shell(self, start: int, lines: list[str]) -> None:
        joined: list[tuple[int, str]] = []
        carry = ""
        for offset, line in enumerate(lines, start=1):
            text = line.split(" #", 1)[0].rstrip()
            if text.lstrip().startswith("#"):
                continue
            if carry:
                joined[-1] = (joined[-1][0], carry + " " + text.rstrip("\\`^").strip())
            else:
                joined.append((start + offset, text.rstrip("\\`^").strip()))
            carry = joined[-1][1] if text.endswith(("\\", "`", "^")) else ""
        for at, command in joined:
            command = re.sub(r"^(?:\$|>|PS [^>]*>)\s*", "", command)
            words = command.split()
            if not words or words[0] in OTHER_PROGRAMS:
                continue
            if words[0].startswith(("python", "py", ".venv", "venv")) and len(words) > 1:
                # A Python command runs the code only when it names one of its modules or files.
                if words[1] == "-m":
                    if len(words) < 3 or not any(s.kind == "module" for s in self.code.lookup(words[2])):
                        continue
                elif words[1].lstrip("./") not in self.code.files:
                    continue
            for flag in FLAG_IN_SHELL.findall(command):
                if flag in ("-m", "-c") and words[0].startswith(("python", "py")):
                    continue
                self.add(at, judge_flag(self.code, flag), flag)


def check(text: str, code: Code) -> Report:
    """Judge every claim a Markdown doc makes about the code."""
    reader = _Reader(code)
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        fence = FENCE.match(line)
        if fence:
            marker, language = fence.group(1), fence.group(2)
            body: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].lstrip().startswith(marker):
                body.append(lines[index])
                index += 1
            reader.block(index - len(body), language, body)
            index += 1
            continue
        number = index + 1
        if HEADING.match(line):
            reader.subject, reader.named = [], []
        for matched in SPAN.finditer(line):
            reader.span(number, matched.group(2))
        reader.prose(number, line)
        index += 1
    return reader.report


# The command -------------------------------------------------------------------------------------------------------


def _counted(count: int, word: str) -> str:
    """A count and what it counts, one or several: "1 claim", "2 claims"."""
    return f"{count} {word}{'' if count == 1 else 's'}"


def run(args: argparse.Namespace) -> int:
    """Check each doc against the code. Exits 1 on a failure, or with --strict a warning, or when nothing was judged."""
    try:
        code = codefacts.read(Path(args.code))
    except codefacts.NotCode as problem:
        print(problem, file=sys.stderr)
        return 1
    if not code.python_files:
        print(f"{code.root} holds no Python files, so there's no code to check the documentation against.", file=sys.stderr)
        return 1
    print(f"code: {code.root} ({_counted(code.python_files, 'Python file')}, sha256 {code.digest[:12]})")
    for unread in code.unread:
        print(f"Couldn't parse {shown(unread)}, so nothing it defines was read.", file=sys.stderr)
    rows: list[dict[str, str]] = []
    judged = failed = warned = 0
    for given in args.docs:
        path = Path(given)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as problem:
            print(f"Couldn't read {given}: {problem.strerror or problem}", file=sys.stderr)
            return 1
        report = check(text, code)
        for found in report.findings:
            rows.append({"doc": given, "line": str(found.line), "status": found.status, "claim": found.claim,
                         "message": found.message})
            if found.status != PASS:
                print(f"{shown(given)}:{found.line}  {found.status.upper():<4}  {shown(found.claim)}  ({shown(found.message)})")
        for skipped in report.not_judged:
            print(f"{shown(given)}: not judged, {skipped}")
        judged += len(report.findings)
        failed += report.count(FAIL)
        warned += report.count(WARN)
        print(f"{shown(given)}: {_counted(len(report.findings), 'claim')} judged, {report.count(PASS)} pass, "
              f"{_counted(report.count(WARN), 'warning')}, {_counted(report.count(FAIL), 'failure')}, "
              f"{_counted(len(report.not_judged), 'block')} not judged")
    if args.csv:
        _write_csv(Path(args.csv), rows)
        print(f"wrote {args.csv}")
    if not judged:
        print("Nothing in the docs names anything in code, so nothing was judged.", file=sys.stderr)
        return 1
    return 1 if failed or (args.strict and warned) else 0


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["doc", "line", "status", "claim", "message"])
        writer.writeheader()
        writer.writerows(rows)

