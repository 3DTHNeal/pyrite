"""Every setting workspace.toml may hold, with the kind of value each takes.

TOML reads a misspelled key as a key of its own, so without a list of the real ones `[assay] forbiden` would be read as
no confidential names at all, and `[chek] strict` as no strict run, each without a word. Each command checks the
settings against this list before it runs: a key it doesn't know is a warning naming the nearest one it does, and a
value of the wrong kind is an error, as a syntax error is, and so is an unknown key in `[assay]` (`STRICT_TABLES`).
The modules that read a setting still check what it holds (that a pattern compiles, that a file exists); this checks
only that it's there by its right name and of its kind.

The commented settings in example/workspace.toml document the same list, and a test holds the two together.
"""
import difflib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class Kind:
    """A kind of value: what it's called in a message, and the test a value must pass."""
    said: str
    test: Any  # Callable[[object], bool]; Any so a lambda needs no annotation.

    def __call__(self, value: object) -> bool:
        return bool(self.test(value))


@dataclass(frozen=True)
class Each:
    """A table whose keys are the workspace's own (a note's name, a confidential name, an address), each holding `kind`."""
    kind: object


WORDS = Kind("text", lambda v: isinstance(v, str))
SWITCH = Kind("true or false", lambda v: isinstance(v, bool))
WHOLE = Kind("a whole number", lambda v: isinstance(v, int) and not isinstance(v, bool))
WORD_LIST = Kind("a list of text", lambda v: isinstance(v, list) and all(isinstance(e, str) for e in v))
DAY = Kind("a date, as 2026-10-31", lambda v: isinstance(v, (date, str)) and not isinstance(v, bool))
CIK = Kind("a whole number", lambda v: (isinstance(v, int) and not isinstance(v, bool)) or (isinstance(v, str) and v.isdigit()))
WORD_OR_LIST = Kind("text or a list of text", lambda v: WORDS(v) or WORD_LIST(v))
ANY_LIST = Kind("a list", lambda v: isinstance(v, list))

# A table is a dict of its keys; a list of tables, as [[sec.company]] writes them, is a list holding one such dict.
SCHEMA: dict[str, object] = {
    "name": WORDS,
    "created": DAY,
    "notes": {"folder": WORDS, "skip": WORD_LIST, "borrows": Each(WORDS), "superseded": Each(WORDS)},
    "check": {
        "strict": SWITCH,
        "sections": [{"notes": WORD_OR_LIST, "headings": WORD_OR_LIST, "min_sourced": WHOLE}],
        "quotations": {"not_sources": WORD_LIST},
    },
    "sources": {"read_json": WORD_LIST, "primary": WORD_LIST},
    "arithmetic": {"rules": [{"name": WORDS, "formula": WORDS}]},
    "assay": {
        "forbidden": WORD_LIST, "unsupported": WORD_LIST, "disclaimers": WORD_LIST, "judgments": WORD_LIST,
        "attributions": WORD_LIST, "cutoff": DAY, "allowed": Each(WORD_LIST), "accept_addresses": Each(WORDS),
        "scope": [{"drafts": WORD_OR_LIST, "notes": WORD_OR_LIST}],
    },
    "consistency": {"entities": WORD_LIST},
    "names": {"preferred": WORD_LIST},
    "proof": {
        "references": WORD_LIST, "companions": WORD_LIST, "personal": WORD_LIST, "allow": WORD_LIST,
        "workspace_sections": WORD_LIST,
        "table_rules": [{"column": WORDS, "name": WORDS, "values": WORD_OR_LIST, "derive": ANY_LIST}],
        "record_logs": [{"record": WORDS, "log": WORDS, "cuts": WORD_LIST, "sessions": WORDS}],
    },
    "drafts": {"records": WORD_LIST, "folder": WORDS, "min_words": WHOLE},
    "sec": {"company": [{"cik": CIK, "name": WORDS}]},
}


def _where(path: tuple[str, ...], listed: bool) -> str:
    """A setting as workspace.toml writes it: `[assay] forbidden`, `[[sec.company]] name`, or `[check]` for a table."""
    if not path:
        return "the settings"
    if len(path) == 1:
        return path[0]
    table, key = ".".join(path[:-1]), path[-1]
    return f"[[{table}]] {key}" if listed else f"[{table}] {key}"


def _table(path: tuple[str, ...], listed: bool) -> str:
    return f"[[{'.'.join(path)}]]" if listed else f"[{'.'.join(path)}]"


# Tables where a key that isn't a setting is an error, not a warning: `[assay]` keeps confidential names out of a draft,
# so `forbiden` read as nothing would let the gate pass every one of them.
STRICT_TABLES = frozenset({("assay",), ("assay", "allowed"), ("assay", "accept_addresses"), ("assay", "scope")})


def _review(value: object, spec: object, path: tuple[str, ...], listed: bool,
            warnings: list[str], errors: list[str]) -> None:
    if isinstance(spec, dict):
        if not isinstance(value, dict):
            errors.append(f"{_where(path, listed)} must be a table of settings, as {_table(path, False)}.")
            return
        for key, given in value.items():
            if key not in spec:
                near = difflib.get_close_matches(key, list(spec), n=1, cutoff=0.6)
                hint = f"; did you mean {near[0]}?" if near else f". {_table(path, listed) if path else 'The top level'} takes " \
                    f"{', '.join(spec)}."
                what = _table((*path, key), False) if not path else f"{_table(path, listed)} {key}"
                if path in STRICT_TABLES:
                    errors.append(f"{what} isn't a setting{hint}")
                else:
                    warnings.append(f"{what} isn't a setting, so it's ignored{hint}")
                continue
            _review(given, spec[key], (*path, key), False, warnings, errors)
    elif isinstance(spec, list):
        if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
            errors.append(f"{_where(path, listed)} must be written as {_table(path, True)} tables, one for each.")
            return
        for entry in value:
            _review(entry, spec[0], path, True, warnings, errors)
    elif isinstance(spec, Each):
        if not isinstance(value, dict):
            errors.append(f"{_where(path, listed)} must be a table, as {_table(path, False)}.")
            return
        for key, given in value.items():
            _review(given, spec.kind, (*path, key), False, warnings, errors)
    elif isinstance(spec, Kind) and not spec(value):
        errors.append(f"{_where(path, listed)} must be {spec.said}, not {value!r}.")


def review(config: dict[str, Any]) -> tuple[list[str], list[str]]:
    """What's wrong with a workspace's settings, as (warnings, errors): a key that isn't a setting is a warning naming
    the nearest that is, and a value of the wrong kind is an error."""
    warnings: list[str] = []
    errors: list[str] = []
    _review(config, SCHEMA, (), False, warnings, errors)
    return warnings, errors


def paths(config: object, spec: object = SCHEMA, at: str = "") -> Iterator[str]:
    """Each setting a config (or the schema itself) holds, as a dotted path such as `assay.forbidden`, read as the
    schema reads it: a key of a list of tables once, and a table of the workspace's own keys as one setting."""
    if isinstance(spec, list) and isinstance(config, list):
        for entry in config:
            yield from paths(entry, spec[0], at)
    elif isinstance(spec, dict) and isinstance(config, dict):
        for key, given in config.items():
            path = f"{at}.{key}" if at else key
            yield path
            if key in spec:
                yield from paths(given, spec[key], path)
