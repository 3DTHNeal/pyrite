"""Reported statistics, recomputed: `drillcore stats`.

A paper, or notes on one, reports a test as its statistic, degrees of freedom and p-value, as APA style writes it:
"t(28) = 2.10, p = .045". The three must agree, and text an assistant wrote often gives a p-value the statistic can't
give, or a significance the numbers don't bear. This reads each such result in the drafts and the notes and works the
p-value out again from the statistic and its degrees of freedom:

- `t(df)`, `F(df1, df2)`, `χ2(df)` (or `chi2`, `χ²`, `X2`, with an optional `N = 90` after the degrees of freedom),
  `r(df)` (or `r = .32, n = 50`, read as df = n - 2) and `z` (written with a decimal point, and not Fisher's z, an
  effect size), each followed in its sentence by `p = .045`, `p < .05`, `p > .05`, `p ≤ .05` or `p ≥ .05`, or a p in
  scientific notation (`p = 2.1 × 10^-8`, `p = 1.2e-9`). Other values may stand between, such as an effect size and its
  interval: "t(28) = 2.10, d = 0.79 (95% CI [0.05, 1.50]), p = .045". A p goes with the nearest statistic before it,
  within its sentence. Italics, a minus sign, a decimal df (a Welch test's), thousands in a df ("1,024") and spaces are
  read as written, and a paragraph is read whole, so a result wrapped across lines is read; a table row is read alone.
- A p a sentence calls corrected or adjusted (Bonferroni, Holm, FDR and the like) isn't the one the statistic gives,
  and isn't judged.
- The p-value is two-tailed, worked out with the statistic's rounding allowed for: "2.10" is anything from 2.095 to
  2.105, so p can be anything in the range those give, and a reported "p = .045" is anything from .0445 to .0455. A
  result passes when the ranges meet, or for "p < .05" when some p in the range is below .05. "p = .000" means below
  .0005, as the place it's written to allows.
- A result that doesn't agree fails. When it's significant at .05 one way and not the other, the finding says so.
  When the p reported is half the two-tailed one, as a one-tailed test gives, it passes if the sentence says the test
  was one-tailed (or one-sided, or directional). If it doesn't, an exact p to three places is a warning, since that's
  no chance agreement; anything coarser fails, saying it would agree as a one-tailed test. A sentence that calls the
  test two-tailed, or not one-tailed or not directional, says no such thing.
- A statistic that can't be, r beyond ±1, a negative F or χ², a p above 1, fails.

And GRIM, the granularity test: a mean of answers that are whole numbers, as a rating scale or a count gives, can only
be a whole total over N. "M = 3.49, N = 25" is no such mean, since 25 answers give 3.48 or 3.52. It's a warning, since
the answers may not be whole numbers (a mean of several items, or of ages in years and months). A mean with more
answers than its places can tell apart (N of 100 or more for two places) can't be tested, and isn't.

Code spans, fenced blocks and notes (<!-- -->) aren't read. Nothing is fetched and nothing is run. Results go in
data/stats.csv, each file named from the workspace's root (drafts/paper.md, research/trial.md); `stats` exits 1 on a
failure. A result quoted to criticise it is judged like any other, and no waiver applies here: say in the text that a
figure is the other paper's, and expect the finding.
"""
import argparse
import csv
import math
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from . import judge, sourcedb
from .drafts import read_draft
from .overlap import draft_files
from .workspace import Workspace

PASS, WARN, FAIL = "pass", "warn", "fail"
REPORT = "stats.csv"
ALPHA = 0.05

# ---------------------------------------------------------------- the distributions

_TINY = 1e-300
_EPS = 3e-16


def _beta_fraction(a: float, b: float, x: float) -> float:
    """The continued fraction of the incomplete beta function, by the modified Lentz method."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > _TINY else _TINY)
    h = d
    for m in range(1, 10000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > _TINY else _TINY)
        c = 1.0 + aa / c
        c = c if abs(c) > _TINY else _TINY
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > _TINY else _TINY)
        c = 1.0 + aa / c
        c = c if abs(c) > _TINY else _TINY
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < _EPS:
            break
    return h


def beta_regularized(a: float, b: float, x: float) -> float:
    """I_x(a, b), the regularized incomplete beta function."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_fraction(a, b, x) / a
    return 1.0 - front * _beta_fraction(b, a, 1.0 - x) / b


def gamma_upper_regularized(s: float, x: float) -> float:
    """Q(s, x), the regularized upper incomplete gamma function: by its series below s + 1, its fraction above."""
    if x <= 0.0:
        return 1.0
    log_front = s * math.log(x) - x - math.lgamma(s)
    if x < s + 1.0:
        term = total = 1.0 / s
        n = s
        for _ in range(10000):
            n += 1.0
            term *= x / n
            total += term
            if abs(term) < abs(total) * _EPS:
                break
        return max(0.0, 1.0 - total * math.exp(log_front))
    b = x + 1.0 - s
    c, d = 1.0 / _TINY, 1.0 / b
    h = d
    for i in range(1, 10000):
        an = -i * (i - s)
        b += 2.0
        d = an * d + b
        d = 1.0 / (d if abs(d) > _TINY else _TINY)
        c = b + an / c
        c = c if abs(c) > _TINY else _TINY
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < _EPS:
            break
    return math.exp(log_front) * h


# Past this many degrees of freedom, t is the normal distribution and F's denominator is χ²'s, to more places than a
# report gives, and the fractions above lose precision.
HUGE_DF = 1e7


def p_value(kind: str, dfs: tuple[float, ...], value: float) -> float:
    """The two-tailed p-value of a statistic (one-tailed by nature for F and χ²). Raises ValueError for a value the
    statistic can't take."""
    if not math.isfinite(value):
        raise ValueError("it's too large to read as a number")
    if kind == "z":
        return math.erfc(abs(value) / math.sqrt(2.0))
    if any(df <= 0 for df in dfs):
        raise ValueError("degrees of freedom must be above 0")
    if kind == "r":
        if abs(value) > 1.0:
            raise ValueError("r lies between -1 and 1")
        if abs(value) == 1.0:
            return 0.0
        df = dfs[0]
        return p_value("t", (df,), value * math.sqrt(df / (1.0 - value * value)))
    if kind == "t":
        df = dfs[0]
        if df > HUGE_DF:
            return p_value("z", (), value)
        return beta_regularized(df / 2.0, 0.5, df / (df + value * value))
    if kind == "F":
        if value < 0:
            raise ValueError("F is never negative")
        d1, d2 = dfs
        if d2 > HUGE_DF:
            return p_value("chi2", (d1,), d1 * value)
        return beta_regularized(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * value)) if value > 0 else 1.0
    if kind == "chi2":
        if value < 0:
            raise ValueError("χ² is never negative")
        return gamma_upper_regularized(dfs[0] / 2.0, value / 2.0)
    raise ValueError(f"no such statistic: {kind}")


# ---------------------------------------------------------------- reading a result

_E = r"[*_]{0,2}"   # emphasis around a letter: *t*, _p_
_NUM = r"[-−–‐]?\s?(?:\d+(?:\.\d*)?|\.\d+)"
# Degrees of freedom: whole, a Welch test's decimal, or thousands grouped by commas ("1,024").
_DF = r"\d{1,3}(?:,\d{3})+(?![\d.])|\d+(?:\.\d+)?"
_N_IS = rf"{_E}[nN]{_E}\s*=\s*"
HEAD = re.compile(
    rf"(?<![\w.'’]){_E}(?:"
    rf"(?P<t>t){_E}\s?\(\s*(?P<t_df>{_DF})\s*\)"
    rf"|(?P<F>F){_E}\s?\(\s*(?P<F_df1>{_DF})\s*,\s*(?P<F_df2>{_DF})\s*\)"
    rf"|(?P<chi>χ2|χ²|chi2|chi-square|X2|Χ2|χ\^2){_E}\s?\(\s*(?P<chi_df>{_DF})\s*(?:,\s*{_N_IS}\d[\d,]*\s*)?\)"
    rf"|(?P<r>r){_E}\s?\(\s*(?P<r_df>{_DF})\s*\)"
    rf"|(?P<rn>r){_E}(?=\s*=\s*{_NUM}\s*,\s*{_N_IS}\d)"
    rf"|(?P<z>[zZ]){_E}"
    rf")\s*=\s*(?P<value>{_NUM})(?![\d.]*\d)(?:\s*,\s*{_N_IS}(?P<n>\d[\d,]*))?")
# A p-value: a decimal, or one in scientific notation ("1.2e-9", "2.1 × 10^-8", "2.1 × 10−8").
_EXPONENT = r"(?:\s*[×x*·]\s*10\s*\^?\s*\(?\s*(?P<exp>[-−–]\s*\d+)\s*\)?|[eE](?P<e>[-−–]\d+))"
P = re.compile(rf"(?<![\w.]){_E}[pP]{_E}\s*(?P<op><=|>=|[=<>≤≥])\s*(?P<p>\d*\.\d+|\d+)(?:{_EXPONENT})?(?![\d.]*\d)")
# A p corrected for several tests isn't the one the statistic gives.
CORRECTED = re.compile(r"\b(?:correct\w*|adjust\w*|Bonferroni|Holm|Šidák|Sidak|Tukey|FDR|Benjamini|Hochberg|family-?wise)\b", re.I)
# What a p may stand after its statistic by, at most, and what ends the statistic's sentence.
BETWEEN = 90
SENTENCE_BREAK = re.compile(r"[.!?]\s+(?=[A-Z])")
ONE_TAILED = re.compile(r"\bone[- ](?:tailed|sided)\b|\bdirectional\b", re.I)
NOT_ONE_TAILED = re.compile(r"\btwo[- ](?:tailed|sided)\b|\bnon-?directional\b|\bnot\s+(?:one[- ](?:tailed|sided)|directional)\b", re.I)
FISHER = re.compile(r"Fisher['’]?s?\s*$", re.I)
COMMENT = re.compile(r"<!--.*?-->", re.S)
CODE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)")
FENCE = re.compile(r"^\s*(?P<mark>`{3,}|~{3,})")
BLOCK_ALONE = re.compile(r"^\s*(?:\||#)")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")


@dataclass(frozen=True)
class Result:
    file: str
    line: int
    check: str      # p-value or GRIM
    verdict: str
    item: str       # the result as written
    detail: str


def _number(text: str) -> float:
    return float(re.sub(r"[−–‐]", "-", text).replace(" ", ""))


def _places(text: str) -> int:
    return len(text.split(".", 1)[1]) if "." in text else 0


def _half_step(text: str) -> float:
    return 0.5 * 10.0 ** -_places(text)


@dataclass(frozen=True)
class Reported:
    """A p-value as written: its value, and how far either side of it the places it's written to reach."""
    value: float
    step: float
    zero: bool


def reported(match: re.Match[str]) -> Reported:
    mantissa = match.group("p")
    exponent = match.group("exp") or match.group("e")
    if exponent:
        scale = 10.0 ** int(_number(exponent))
        return Reported(float(mantissa) * scale, _half_step(mantissa) * scale, False)
    value = float(mantissa)
    # "p = .000" means below .0005; "p = 0", written to no place, the same: no report gives p to none.
    step = _half_step(mantissa) if "." in mantissa else 0.0005
    return Reported(value, step, value == 0.0)


def _shown(p: float) -> str:
    """A p-value as a reader writes one: to three places, or as below .001."""
    if p < 0.001:
        return "p < .001"
    return "p = " + f"{p:.3f}".lstrip("0")


def _bare(p: float) -> str:
    shown = _shown(p)
    return shown if shown.startswith("p <") else shown[4:]


def _range(kind: str, dfs: tuple[float, ...], written: str) -> tuple[float, float]:
    """The p-values a statistic written to its places can give, lowest first. Raises ValueError for an impossible one."""
    value = _number(written)
    p_value(kind, dfs, value)   # the statistic as written must be one it can take
    step = _half_step(written)
    low, high = max(abs(value) - step, 0.0), abs(value) + step
    if kind == "r":
        high = min(high, 1.0)
    ends = [p_value(kind, dfs, end) for end in (low, high)]
    return min(ends), max(ends)


def _agrees(op: str, said: Reported, low: float, high: float) -> bool:
    """Whether some p in [low, high] is what's reported."""
    if op == "=":
        if said.zero:
            return low < said.step
        return low <= said.value + said.step and high >= said.value - said.step
    if op == "<":
        return low < said.value
    if op in ("≤", "<="):
        return low <= said.value
    if op == ">":
        return high > said.value
    return high >= said.value


def _significant(op: str, said: Reported) -> bool | None:
    """Whether a reported p says significant at .05: None when it doesn't say."""
    if op == "=":
        return said.value <= ALPHA if said.value != ALPHA else None
    if op in ("<", "≤", "<="):
        return True if said.value <= ALPHA else None
    return False if said.value >= ALPHA else None


def _kind(head: re.Match[str]) -> tuple[str, tuple[float, ...]]:
    def df(text: str) -> float:
        return float(text.replace(",", ""))
    if head.group("t"):
        return "t", (df(head.group("t_df")),)
    if head.group("F"):
        return "F", (df(head.group("F_df1")), df(head.group("F_df2")))
    if head.group("chi"):
        return "chi2", (df(head.group("chi_df")),)
    if head.group("r"):
        return "r", (df(head.group("r_df")),)
    if head.group("rn"):
        return "r", (df(head.group("n")) - 2,)
    return "z", ()


def judge_result(head: re.Match[str], p: re.Match[str], sentence: str) -> tuple[str, str]:
    """A statistic read by `HEAD` and its p read by `P`, judged: (verdict, detail)."""
    kind, dfs = _kind(head)
    op, said = p.group("op"), reported(p)
    if said.value > 1.0:
        return FAIL, f"p = {p.group('p')} can't be: a p-value is at most 1"
    try:
        low, high = _range(kind, dfs, head.group("value"))
        middle = p_value(kind, dfs, _number(head.group("value")))
    except (ValueError, OverflowError) as problem:
        return FAIL, f"the statistic can't be: {problem}"
    recomputed = f"the statistic gives {_shown(middle)} (two-tailed"
    recomputed += f"; from {_bare(low)} to {_bare(high)} with its rounding)" if _shown(low) != _shown(high) else ")"
    one_tailed = kind in ("t", "z", "r") and _agrees(op, said, low / 2.0, high / 2.0)
    if _agrees(op, said, low, high):
        return PASS, recomputed
    declared = bool(ONE_TAILED.search(sentence)) and not NOT_ONE_TAILED.search(sentence)
    if one_tailed and declared:
        return PASS, f"{recomputed}, and the sentence says the test was one-tailed, which halves it"
    # Exact to three places, half the two-tailed p is no chance agreement; to two, it often is, so that fails as below.
    if one_tailed and op == "=" and (_places(p.group("p")) >= 3 or said.value < 0.001):
        return WARN, (f"{recomputed}; the p reported is half that, as a one-tailed test gives, but the sentence doesn't "
                      "say the test was one-tailed")
    written, worked = _significant(op, said), middle <= ALPHA
    flip = ""
    if written is not None and written != worked:
        flip = ("; significant at .05 as reported, and not as recomputed" if written
                else "; not significant at .05 as reported, and significant as recomputed")
    halved = "; it would agree as a one-tailed test, which the sentence doesn't say" if one_tailed else ""
    return FAIL, f"p {op} {p.group('p')}{p.group(0)[p.end('p') - p.start():].rstrip()} as reported, but {recomputed}{flip}{halved}"


def results_in(flat: str) -> Iterator[tuple[int, int, str, str]]:
    """Each statistic in a paragraph with its p, as (start, end, verdict, detail). A p belongs to the nearest
    statistic before it in its sentence, within `BETWEEN` characters, with no other statistic between."""
    heads = list(HEAD.finditer(flat))
    for index, head in enumerate(heads):
        if head.group("rn") and not (head.group("n") or "").replace(",", "").isdigit():
            continue
        if head.group("z") and ("." not in head.group("value") or FISHER.search(flat[:head.start()])):
            continue  # "z = 3" in a simulation's settings, or Fisher's z, an effect size: no test statistic.
        stop = min(heads[index + 1].start() if index + 1 < len(heads) else len(flat), head.end() + BETWEEN)
        p = P.search(flat, head.end(), stop)
        if p is None:
            continue
        between = flat[head.end():p.start()]
        if SENTENCE_BREAK.search(between) or CORRECTED.search(between[-40:]):
            continue
        sentence = judge.sentence_at(flat, head.start())
        verdict, detail = judge_result(head, p, sentence)
        yield head.start(), p.end(), verdict, detail


# ---------------------------------------------------------------- GRIM

_MEAN_VALUE = r"(?P<mean>\d+\.\d+)"
N_NEAR = re.compile(r"(?<![\w.])[*_]{0,2}[nN][*_]{0,2}\s*=\s*(?P<n>\d[\d,]*)(?![\d.,]*\d)")
MEAN = re.compile(rf"(?<![\w.])(?:[*_]{{0,2}}M[*_]{{0,2}}\s*=\s*|(?:[Mm]ean|[Aa]verage)\b[^.=\d;]{{0,40}}?\b(?:was|of|is|=)\s+){_MEAN_VALUE}(?![\d.]*\d)")
NEAR = 80


def grim(mean: str, n: int) -> tuple[bool, list[str]]:
    """Whether a mean written to its places can be a whole total over n answers, and the nearest that can when not.
    Always true when n is too large for the places to tell totals apart."""
    places = _places(mean)
    if n <= 0 or n >= 10 ** places:
        return True, []
    value = float(mean)
    step = _half_step(mean)
    totals = range(math.floor((value - step) * n), math.ceil((value + step) * n) + 1)
    if any(abs(total / n - value) <= step + 1e-9 for total in totals):
        return True, []
    below, above = math.floor(value * n), math.ceil(value * n)
    return False, [f"{below / n:.{places}f}", f"{above / n:.{places}f}"]


def _bracket(flat: str, at: int) -> tuple[int, int] | None:
    """The innermost round brackets around a place, as (start, end), if any."""
    depth, start = 0, -1
    for i in range(at - 1, -1, -1):
        if flat[i] == ")":
            depth += 1
        elif flat[i] == "(":
            if depth == 0:
                start = i
                break
            depth -= 1
    if start < 0:
        return None
    depth = 0
    for i in range(at, len(flat)):
        if flat[i] == "(":
            depth += 1
        elif flat[i] == ")":
            if depth == 0:
                return start, i
            depth -= 1
    return None


def n_of(flat: str, mean: re.Match[str], means: list[re.Match[str]]) -> int | None:
    """The N a mean is reported with: one inside the same brackets; else the first after it, else the nearest before
    it, within `NEAR` characters, with no other mean and no sentence's end between."""
    found = list(N_NEAR.finditer(flat))

    def clear(a: int, b: int) -> bool:
        return not SENTENCE_BREAK.search(flat[a:b]) and not any(a <= other.start() < b for other in means if other is not mean)

    inside = _bracket(flat, mean.start())
    if inside is not None:
        near = [n for n in found if inside[0] < n.start() < inside[1]
                and clear(min(n.end(), mean.end()), max(n.start(), mean.start()))]
        if near:
            return int(min(near, key=lambda n: abs(n.start() - mean.start())).group("n").replace(",", ""))
    after = [n for n in found if mean.end() <= n.start() <= mean.end() + NEAR and clear(mean.end(), n.start())]
    if after:
        return int(after[0].group("n").replace(",", ""))
    before = [n for n in found if mean.start() - NEAR <= n.end() <= mean.start() and clear(n.end(), mean.start())]
    return int(before[-1].group("n").replace(",", "")) if before else None


def grim_in(flat: str) -> Iterator[tuple[int, str, str, str]]:
    """Each mean of a paragraph with an N that GRIM can test, as (start, verdict, item, detail)."""
    means = list(MEAN.finditer(flat))
    for mean in means:
        n = n_of(flat, mean, means)
        if n is None:
            continue
        written = mean.group("mean")
        try:
            if n >= 10 ** _places(written):
                continue
            possible, nearest = grim(written, n)
        except (OverflowError, ValueError):
            continue
        if possible:
            yield mean.start(), PASS, f"{written}, n = {n}", f"a whole total of {n} answers gives it"
        else:
            yield mean.start(), WARN, f"{written}, n = {n}", (
                f"no total of {n} whole-number answers gives a mean of {written}: the nearest are {nearest[0]} or "
                f"{nearest[1]}. If the answers are whole numbers (a rating, a count), the mean or the N is wrong")


# ---------------------------------------------------------------- reading a file

def readable(text: str) -> list[str]:
    """The text's lines with what a reader doesn't see as prose blanked, each keeping its place: notes (<!-- -->), code
    spans and fenced blocks."""
    text = COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    out: list[str] = []
    fence = ""
    for line in text.split("\n"):
        opened = FENCE.match(line)
        if fence:
            if opened and opened.group("mark")[0] == fence[0] and len(opened.group("mark")) >= len(fence):
                fence = ""
            out.append("")
            continue
        if opened:
            fence = opened.group("mark")
            out.append("")
            continue
        out.append(CODE.sub(lambda m: " " * len(m.group(0)), line))
    return out


def paragraphs(lines: list[str]) -> Iterator[tuple[int, str]]:
    """The text's paragraphs, each as (its first line's number, its lines joined by spaces), so a result wrapped across
    lines reads whole. A table row and a heading stand alone, and a list item starts a paragraph of its own."""
    start, block = 0, list[str]()
    for line_no, line in enumerate(lines, 1):
        alone = BLOCK_ALONE.match(line)
        if not line.strip() or alone or LIST_ITEM.match(line):
            if block:
                yield start, " ".join(block)
            start, block = line_no, list[str]()
            if alone:
                yield line_no, line
                continue
            if not line.strip():
                continue
        if not block:
            start = line_no
        block.append(line)
    if block:
        yield start, " ".join(block)


def judge_text(name: str, text: str) -> list[Result]:
    """Every reported result and testable mean in a text, judged."""
    found: list[Result] = []
    lengths = [len(line) + 1 for line in text.split("\n")]
    for first, flat in paragraphs(readable(text)):
        def line(at: int, first: int = first) -> int:
            # A paragraph's lines are joined by one space each, so each line keeps its length plus one.
            seen = 0
            for offset, length in enumerate(lengths[first - 1:]):
                seen += length
                if seen > at:
                    return first + offset
            return first
        for start, end, verdict, detail in results_in(flat):
            found.append(Result(name, line(start), "p-value", verdict, " ".join(flat[start:end].split()), detail))
        for start, verdict, item, detail in grim_in(flat):
            found.append(Result(name, line(start), "GRIM", verdict, item, detail))
    return found


def _name(ws: Workspace, path: Path) -> str:
    """A file as the report names it: from the workspace's root, so a draft and a note of one name are told apart."""
    try:
        return path.resolve().relative_to(ws.root.resolve()).as_posix()
    except ValueError:
        return path.name


def files(ws: Workspace, named: list[str]) -> list[Path]:
    """The drafts named, or with none named every draft and every note."""
    if named:
        return [judge.resolve(ws, given) for given in named]
    return draft_files(ws) + list(sourcedb.note_files(ws))


def check(ws: Workspace, named: list[str] | None = None) -> tuple[list[Result], int]:
    """Judge the files and write data/stats.csv, returning the results and how many files were read. Raises
    ValueError for a draft named that isn't there."""
    paths = files(ws, named or [])
    results = [result for path in paths for result in judge_text(_name(ws, path), read_draft(path))]
    ws.data.mkdir(parents=True, exist_ok=True)
    with (ws.data / REPORT).open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["file", "line_no", "check", "verdict", "item", "detail"])
        writer.writerows((r.file, r.line, r.check, r.verdict, r.item, r.detail) for r in results)
    return results, len(paths)


def run(ws: Workspace, _con: object, args: argparse.Namespace) -> int:
    """Print each failure and warning, then a count. Exits 1 when a result fails."""
    try:
        results, read = check(ws, list(getattr(args, "drafts", None) or []))
    except ValueError as problem:
        print(problem, file=sys.stderr)
        return 1
    for r in results:
        if r.verdict != PASS:
            print(f"  {r.verdict.upper()} {r.check} {r.file}:{r.line} {r.item!r}: {r.detail}")
    if not results:
        print(f"No reported statistics or means were found in {read} file{'' if read == 1 else 's'}.")
    failed = sum(r.verdict == FAIL for r in results)
    warned = sum(r.verdict == WARN for r in results)
    print(f"{failed} failed, {warned} warned, {sum(r.verdict == PASS for r in results)} passed")
    print(f"wrote {ws.data / REPORT}")
    return 1 if failed else 0
