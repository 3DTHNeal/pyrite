"""What a code base defines, read from its Python source with `ast`, so documentation written about it can be checked
against it (see `codedocs`).

Every `.py` file under a folder is parsed, never imported or run: a file's code can't do anything while it's read. From
each it keeps the modules, classes, functions and methods with their signatures, the constants set to a literal, the
exceptions a function raises itself, the command-line flags an `add_argument` call names, and every name and string the
code writes, so a configuration key or environment variable the code reads can be found as the string it is. Every file
under the folder is listed too, so a path the documentation names can be found.

Folders that hold tools rather than the code (`.git`, `.venv`, `node_modules`, caches) are left out, and so is a link that
leads out of the folder.
"""
import ast
import hashlib
import os
import re
import stat
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

# Folders a code base keeps beside its code, which hold someone else's code or nothing worth checking a doc against.
SKIPPED = frozenset({".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules", "__pycache__", ".mypy_cache",
                     ".ruff_cache", ".pytest_cache", ".tox", "build", "dist", "site-packages"})
# A source file larger than this is listed as a file but not parsed, so a hostile tree can't make reading it cost much.
MOST_BYTES = 2 * 1024 * 1024
# The most files listed, and the most bytes of Python parsed in all, for the same reason.
MOST_FILES = 50_000
MOST_TOTAL = 256 * 1024 * 1024
# A name written in capitals, as a module-level constant is: MAX_SAMPLES.
CONSTANT = re.compile(r"_*[A-Z][A-Z0-9_]*|__[a-z][a-z0-9_]*__")
WORD = re.compile(r"[A-Za-z_][\w-]*")


class NotCode(ValueError):
    """The folder named as the code can't be read."""


@dataclass(frozen=True)
class Param:
    name: str
    # positional_only, positional, var_positional, keyword_only or var_keyword.
    kind: str
    # As the source writes them, normalized by `ast.unparse`; None when there is none.
    default: str | None = None
    annotation: str | None = None


@dataclass(frozen=True)
class Signature:
    params: tuple[Param, ...]
    returns: str | None = None


@dataclass(frozen=True)
class Symbol:
    """Something the code defines: a module, class, function, method or constant."""
    # Its full dotted name, from the folder down: orebody.grading.Sample.grade.
    name: str
    kind: str
    file: str
    line: int
    # How it's called: a function's parameters, a method's without self or cls, a class's from __init__ or its
    # dataclass fields. None for a module or constant.
    signature: Signature | None = None
    # A constant's value as the source writes it.
    value: str | None = None
    # The exceptions a function's own body raises by name.
    raises: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Flag:
    flag: str
    file: str
    line: int
    default: str | None = None


@dataclass
class Code:
    root: Path
    symbols: dict[str, list[Symbol]] = field(default_factory=dict)
    flags: dict[str, Flag] = field(default_factory=dict)
    files: set[str] = field(default_factory=set)
    dirs: set[str] = field(default_factory=set)
    # The basenames of the files, so a doc can name grading.py without its folder.
    basenames: set[str] = field(default_factory=set)
    # Every identifier and string literal the code writes.
    identifiers: set[str] = field(default_factory=set)
    strings: set[str] = field(default_factory=set)
    # The words inside those strings, so a table a query names or a key a message names is found too.
    string_words: set[str] = field(default_factory=set)
    # Names a module imports at its top level, to be bound to what they name once every module is read: (the name in
    # the importing module, the dotted name it imports).
    reexports: list[tuple[str, str]] = field(default_factory=list)
    # Classes with no __init__ of their own, and the bases one may come from.
    bases: list[tuple[Symbol, list[str]]] = field(default_factory=list)
    # Python files that couldn't be parsed or were too large, relative to the root.
    unread: list[str] = field(default_factory=list)
    python_files: int = 0
    # A SHA-256 hash of every Python file's path and bytes, so a verdict names the exact code it was given.
    digest: str = ""

    def lookup(self, name: str) -> list[Symbol]:
        """Everything defined under a dotted name, or under any dotted name it ends: average, grading.average and
        orebody.grading.average all find the same function."""
        return self.symbols.get(name, [])

    def add(self, symbol: Symbol) -> None:
        """Index a definition under every dotted ending of its name. A name bound again replaces what it was bound
        to before, as it does when the code runs: the last `def f` or `MAX = ...` in a module is the one that counts."""
        parts = symbol.name.split(".")
        for start in range(len(parts)):
            key = ".".join(parts[start:])
            kept = [s for s in self.symbols.get(key, []) if s.name != symbol.name]
            self.symbols[key] = [*kept, symbol]


def _unparse(node: ast.AST | None) -> str | None:
    return None if node is None else ast.unparse(node)


def signature_of(function: ast.FunctionDef | ast.AsyncFunctionDef, method: bool = False) -> Signature:
    """A function's parameters as a caller passes them. A method's first parameter, self or cls, isn't passed, unless
    the method is a static one."""
    arguments = function.args
    positional = [*arguments.posonlyargs, *arguments.args]
    defaults: list[ast.expr | None] = [None] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults)
    params: list[Param] = []
    for index, (argument, default) in enumerate(zip(positional, defaults, strict=True)):
        kind = "positional_only" if index < len(arguments.posonlyargs) else "positional"
        params.append(Param(argument.arg, kind, _unparse(default), _unparse(argument.annotation)))
    if arguments.vararg:
        params.append(Param(arguments.vararg.arg, "var_positional", None, _unparse(arguments.vararg.annotation)))
    for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True):
        params.append(Param(argument.arg, "keyword_only", _unparse(default), _unparse(argument.annotation)))
    if arguments.kwarg:
        params.append(Param(arguments.kwarg.arg, "var_keyword", None, _unparse(arguments.kwarg.annotation)))
    decorators = {_unparse(d) for d in function.decorator_list}
    if method and "staticmethod" not in decorators and params and params[0].kind in ("positional_only", "positional"):
        params = params[1:]
    return Signature(tuple(params), _unparse(function.returns))


def _is_dataclass(node: ast.ClassDef) -> bool:
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if (_unparse(target) or "").split(".")[-1] == "dataclass":
            return True
    return False


def class_signature(node: ast.ClassDef) -> Signature | None:
    """How a class is called: its __init__, or for a dataclass its fields in order."""
    for item in node.body:
        if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and item.name == "__init__":
            return signature_of(item, method=True)
    if _is_dataclass(node):
        params = []
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                if (_unparse(item.annotation) or "").startswith(("ClassVar", "typing.ClassVar")):
                    continue
                params.append(Param(item.target.id, "positional", _unparse(item.value), _unparse(item.annotation)))
        return Signature(tuple(params))
    return None


def _raised(function: ast.AST) -> frozenset[str]:
    """The exceptions a function's own body raises by name, leaving out those of functions defined inside it."""
    found: set[str] = set()
    stack = list(ast.iter_child_nodes(function))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            continue
        if isinstance(node, ast.Raise) and node.exc is not None:
            target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            name = _unparse(target) or ""
            found.update({name, name.split(".")[-1]})
        stack.extend(ast.iter_child_nodes(node))
    return frozenset(found)


def _module_name(relative: str) -> str:
    parts = relative[:-3].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _imported_from(module: str, relative: str, node: ast.ImportFrom) -> str | None:
    """The dotted module an import names, with a relative one (`from .decoder import X`) read from where it is."""
    if not node.level:
        return node.module
    package = module if relative.endswith("__init__.py") else module.rpartition(".")[0]
    parts = package.split(".") if package else []
    if node.level - 1 > len(parts):
        return None
    base = parts[:len(parts) - (node.level - 1)]
    return ".".join([*base, *([node.module] if node.module else [])]) or None


def _read_module(code: Code, relative: str, tree: ast.Module) -> None:
    module = _module_name(relative)
    if module:
        code.add(Symbol(module, "module", relative, 1))

    def define(body: list[ast.stmt], prefix: str, in_class: bool) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                code.add(Symbol(f"{prefix}.{node.name}".lstrip("."), "method" if in_class else "function", relative,
                                node.lineno, signature_of(node, method=in_class), raises=_raised(node)))
            elif isinstance(node, ast.ClassDef):
                name = f"{prefix}.{node.name}".lstrip(".")
                symbol = Symbol(name, "class", relative, node.lineno, class_signature(node))
                code.add(symbol)
                if symbol.signature is None and node.bases:
                    code.bases.append((symbol, [_unparse(b) or "" for b in node.bases]))
                define(node.body, name, True)
            elif isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        kind = "constant" if CONSTANT.fullmatch(target.id) else "variable"
                        code.add(Symbol(f"{prefix}.{target.id}".lstrip("."), kind, relative, node.lineno,
                                        value=_unparse(node.value)))
            elif isinstance(node, ast.ImportFrom) and not in_class:
                source = _imported_from(module, relative, node)
                for alias in node.names:
                    if source and alias.name != "*":
                        code.reexports.append((f"{prefix}.{alias.asname or alias.name}".lstrip("."), f"{source}.{alias.name}"))
            elif isinstance(node, ast.If):
                # Definitions guarded by a version or import check are still the module's.
                define([*node.body, *node.orelse], prefix, in_class)
            elif isinstance(node, ast.Try | ast.TryStar):
                handlers = [statement for handler in node.handlers for statement in handler.body]
                define([*node.body, *handlers, *node.orelse, *node.finalbody], prefix, in_class)

    define(tree.body, module, False)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            code.identifiers.add(node.id)
        elif isinstance(node, ast.Attribute):
            code.identifiers.add(node.attr)
        elif isinstance(node, ast.arg | ast.keyword) and node.arg:
            code.identifiers.add(node.arg)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            code.identifiers.add(node.name)
        elif isinstance(node, ast.alias):
            code.identifiers.update((node.asname or node.name).split("."))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if len(node.value) <= 200:
                code.strings.add(node.value)
            code.string_words.update(WORD.findall(node.value[:10_000]))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
            _read_flags(code, relative, node)


def _read_flags(code: Code, relative: str, call: ast.Call) -> None:
    default = next((_unparse(k.value) for k in call.keywords if k.arg == "default"), None)
    for argument in call.args:
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str) and argument.value.startswith("-"):
            code.flags.setdefault(argument.value, Flag(argument.value, relative, call.lineno, default))


def _walk(root: Path) -> Iterator[tuple[str, Path]]:
    """Each file under the root, as its path from the root with / between parts, leaving out tooling folders and
    links that lead out of the root."""
    for folder, dirs, names in os.walk(root):
        here = Path(folder)
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED and not d.endswith(".egg-info")
                         and not (here / d).is_symlink())
        for name in sorted(names):
            path = here / name
            if path.is_symlink():
                try:
                    path.resolve(strict=True).relative_to(root)
                except (OSError, ValueError):
                    continue
            yield path.relative_to(root).as_posix(), path


def read(root: Path) -> Code:
    """Read every file under a folder, and parse each Python file."""
    if not root.is_dir():
        raise NotCode(f"{root} isn't a folder, so there's no code to check the documentation against.")
    root = root.resolve()
    code = Code(root)
    digest = hashlib.sha256()
    total = 0
    for count, (relative, path) in enumerate(_walk(root)):
        if count >= MOST_FILES:
            break
        code.files.add(relative)
        code.basenames.add(relative.rsplit("/", 1)[-1])
        parts = relative.split("/")[:-1]
        code.dirs.update("/".join(parts[:end]) for end in range(1, len(parts) + 1))
        if not relative.endswith(".py"):
            continue
        code.python_files += 1
        try:
            status = path.stat()
            if not stat.S_ISREG(status.st_mode) or status.st_size > MOST_BYTES:
                raise ValueError("not a regular file, or too large")
            data = path.read_bytes()
            tree = ast.parse(data, filename=relative)
            total += len(data)
            if total > MOST_TOTAL:
                raise ValueError("too much code")
            _read_module(code, relative, tree)
        except (OSError, ValueError, SyntaxError, RecursionError, MemoryError):
            code.unread.append(relative)
            continue
        digest.update(relative.encode() + b"\0" + hashlib.sha256(data).digest())
    _bind(code)
    code.digest = digest.hexdigest()
    return code


def _bind(code: Code) -> None:
    """Bind what modules import at their top level, so a package's `from .decoder import JSONDecoder` makes
    `json.JSONDecoder` a name it defines, and give a class with no __init__ the one it inherits from a base the code
    defines. Each runs a few times over, for a name imported through another import."""
    for _ in range(3):
        for name, target in code.reexports:
            if code.symbols.get(name):
                continue
            found = [s for s in code.lookup(target) if s.name.endswith(target)]
            if found:
                code.add(replace(found[-1], name=name))
    for _ in range(3):
        for symbol, bases in code.bases:
            if any(s.signature for s in code.lookup(symbol.name) if s.name == symbol.name):
                continue
            for base in bases:
                inherited = [s for s in code.lookup(base) if s.kind == "class" and s.signature is not None]
                if inherited:
                    code.add(replace(symbol, signature=inherited[-1].signature))
                    break
