"""Dealbreakers: what you'd rather not apply to, whatever else a posting has going for it. They're set under
[dealbreakers] in search.toml, or on the dashboard's Settings › Dealbreakers, which shows what each holds back now.

A job with a dealbreaker isn't judged by the daily run, isn't written under Being tailored and isn't offered as a new
listing, unless you pick it with Tailor or Tailor it anyway, which overrides them all. Nothing is dropped and no score
changes: it stays in Prospects, marked Dealbreaker with why, so a rule that catches too much is easy to see and to
undo. The filters under [location], [[track]] and [scoring] still decide what's kept at all.

- places: towns and areas you won't work in, as plain names, each matched as [location] places are. A posting is held
  back only when every place it lists is one of them, so "Shelbyville, IL | Remote" is still open to you.
- companies: employers, each matched as whole words in the employer's name, so "Spacely" holds back "Spacely
  Sprockets, Inc.".
- words: plain words or phrases, each matched whole and in any case, in the title or the posting.
- ghost_jobs: a possible ghost, by the rules under [freshness].
- older_than_days: first posted more than this many days ago, by the earliest date on record, so a repost doesn't
  make an old job new. Left out, it's off.
- min_pay: even the top of its range, as a year's pay in the currency [pay] compares in, under this. A posting that
  gives no pay, or gives it in another currency, isn't held back by it. Left out, it's off.
- contract: contract, temporary, part-time and freelance roles, by the title or the posting's own words.
- flags: the [scoring] flags, by label, that rule a job out rather than only cost it points.
"""
import json
import re
import tomllib
from datetime import date
from functools import lru_cache
from typing import Any

from . import confirm, pay, phrases, score, settings, signals, store, tomledit, util

TABLE = "dealbreakers"
LISTS = ("places", "companies", "words")
SWITCHES = ("ghost_jobs", "contract")
# Each whole number's least and greatest. Left out, or saved empty from the page, the rule is off.
NUMBERS = {"older_than_days": (1, 3650), "min_pay": (1, 10_000_000)}
KEYS = (*LISTS, "ghost_jobs", "older_than_days", "min_pay", "contract", "flags")
# The jobs a dealbreaker holds back: the ones a run could still judge or write. A draft that's ready, or anything sent,
# is past that, so it's left alone.
STATUSES = ("new", "shortlisted", "needs_fix")
MAX_ITEMS = 100
MAX_TEXT = 120
# How many held-back jobs a preview names. It counts them all.
PREVIEW_NAMED = 40
# How many a run's field report names, the newest first. It counts them all.
REPORT_NAMED = 3
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# A title that says the role is for a while or part of the week. "Contract" before a word that makes it someone who
# manages contracts, as in "Contract Manager", isn't one.
CONTRACT_TITLE = re.compile(
    r"\b(?:contract(?:or)?|temp(?:orary)?|part[- ]time|fixed[- ]term|seasonal|freelance|interim)\b"
    r"(?!\s+(?:manag|administ|special|analy|negotiat|complian|attorney|counsel|lawyer|officer|lifecycle|manufactur|review)\w*)",
    re.I)
# The posting saying so in its own words. Each asks for more than the word alone, since "contract" and "part-time" turn
# up in benefits text, in "government contracts" and in "full-time and part-time roles across the company".
CONTRACT_TEXT = re.compile(
    r"\bcontract[- ]to[- ]hire\b"
    r"|\btemp[- ]to[- ](?:hire|perm)\b"
    r"|\b(?:employment|job|position|work)\s+type\s*[:\-–]?\s*(?:contract|temporary|temp|part[- ]time|fixed[- ]term|seasonal|freelance)\b"
    r"|\b(?:a|an|this|the)\s+(?:\d{1,2}[- ](?:month|week)\s+)?(?:contract|temporary|temp|part[- ]time|fixed[- ]term|seasonal|freelance)"
    r"\s+(?:role|position|job|opportunity|assignment|engagement)\b"
    r"|\b\d{1,2}[- ]?(?:month|mo\.?)\s+(?:contract|assignment|engagement)\b"
    r"|\b(?:w-?2|1099|c2c|corp[- ]to[- ]corp)\s+(?:contract|only|basis|position|role)\b",
    re.I)

# What makes such words say the role isn't one, read in the words just before them in their part of the sentence: a denial
# of them, not of something else a contract role does without ("no visa sponsorship for a contract role"), or work done
# on one, as in "You will manage a 12-month engagement" (#817). "This contract role" is one whatever is denied of it.
# A denial ends where the sentence goes on to something else, as in "is not remote and is a contract position" and "do not
# provide benefits for a contract position", unless it's the contract that's looked for, called so or filled with.
_NOT = r"(?:\b(?:not|never|nor|without|rather than|instead of)|n['’]t)(?!\s+(?:just|only|merely|simply)\b)"
_ENDS_DENIAL = (
    r"(?:and|but|is|because|since)\b|(?<!\bnot\s)(?:with\b|(?<!\blooking\s)(?<!\bhiring\s)(?<!\brecruiting\s)(?<!\bsearching\s)(?<!\bapplying\s)for\b"
    r"|(?<!ed\s)(?<!\bthis\s)(?<!\bit\s)as\b)")
_DENIED = re.compile(
    rf"(?:\bno(?:\s+(?:current|longer))?|{_NOT}(?:\s+(?:fill|staff|cover|replace)(?:\s+[\w'’-]+){{1,4}}\s+with"
    rf"|(?:\s+(?!(?:available|offered|provided|included|paid|eligible|covered|possible)\b|{_ENDS_DENIAL})[\w'’-]+){{0,6}}))\s*$", re.I)
# Work needs a verb with the contract as its object, so "Contoso Staffing is hiring a contract position", "a leading bank
# has" one and "You will support customers in" one are all contract roles. A verb that is a noun too, as "lead" and
# "support" are, needs what makes it one before it, as "you will" does. Read up to the article the match starts with.
_VERBS = "manage|deliver|run|oversee|supervise|negotiate|execute|coordinate|administer|win|sell|scope"
_WORK_ON = re.compile(
    rf"(?:(?:^\s*|\b(?:you|will|must|can|to|and)\s+|['’]ll\s+)(?:{_VERBS})|(?:\b(?:you|will|must|can|to)|['’]ll)\s+(?:\w+\s+and\s+)?(?:lead|support)"
    r"|\b(?:managing|leading|delivering|running|overseeing|supervising|negotiating|executing|coordinating|administering|winning|selling|scoping"
    r"|supporting|managed|led|delivered|ran|oversaw|supervised|negotiated|executed|coordinated|administered|won|sold|scoped|supported))"
    r"\s+(?:an?|each|every|one|our|your|their|its)"
    r"(?:\s+(?!(?:is|are|was|has|have|in|on|as|for|with|under|through|via|during|by)\b)[\w'’-]+){0,2}\s*$", re.I)
_ARTICLE = re.compile(r"an?\b", re.I)
_PART_ENDS = re.compile(r"[.!?;:,|()\[\]\n]|\s[-–—]\s|\bbut\b", re.I)


def _contract_said(title: str, body: str) -> re.Match[str] | None:
    """What says a job is a contract or part-time role: its title, or the first of the posting's words for one that
    aren't denied, asked as a question, or about work done on somebody else's contract. A title names the job, so it's
    never about that work: "Support Engineer - Contract" is a contract role."""
    for pattern, text in ((CONTRACT_TITLE, title), (CONTRACT_TEXT, f"{title}\n{body}")):
        for found in pattern.finditer(text):
            before = _PART_ENDS.split(text[max(0, found.start() - 80):found.start()])[-1]
            asked = text[found.end():found.end() + 1] == "?"
            sure = re.match(r"(?:this|the)\b", found.group(0), re.I) and not re.search(r"\bnot\s*$", before, re.I)
            article = _ARTICLE.match(found.group(0))
            work = pattern is CONTRACT_TEXT and _WORK_ON.search(before + (article[0] if article else ""))
            if sure or not (asked or _DENIED.search(before) or work):
                return found
    return None


# What a new [dealbreakers] says above itself, when a save from the page is the first to write one.
HEADER = (
    "# What you'd rather not apply to. A job with one of these stays in Prospects, marked Dealbreaker with why, but the",
    "# daily run doesn't judge or tailor it, unless you pick it with Tailor or Tailor it anyway. Settings ›",
    "# Dealbreakers on the dashboard sets them and shows what each holds back now.",
    "[dealbreakers]",
)


def _strings(value) -> tuple[str, ...]:
    """A list of plain words from search.toml, tolerating one written without its brackets and skipping blanks."""
    return tuple(text for text in (str(item).strip() for item in score._plain(value)) if text)


def rules(cfg: dict[str, Any]) -> dict[str, Any]:
    """[dealbreakers] as the checks read it. Anything left out, or of the wrong kind, is off: `store.config_problems`
    is what says so."""
    raw = cfg.get(TABLE)
    raw = raw if isinstance(raw, dict) else {}
    found: dict[str, Any] = {key: _strings(raw.get(key)) for key in (*LISTS, "flags")}
    for key in SWITCHES:
        found[key] = raw.get(key) is True
    for key in NUMBERS:
        value = raw.get(key)
        found[key] = value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None
    return found


def on(cfg: dict[str, Any]) -> list[str]:
    """The rules that can hold a job back, by key, in the order the page shows them."""
    found = rules(cfg)
    return [key for key in KEYS if found[key]]


@lru_cache(maxsize=256)
def _compiled(names: tuple[str, ...], place: bool) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Each plain name with its pattern, as [location] places read theirs, and as written: only a [[track]] title takes its plural too."""
    return tuple((name, re.compile(score.plain_pattern(name, place=place), re.I)) for name in names)


def _quoted(text: str) -> str:
    return f"“{' '.join(text.split())[:60]}”"


def check(job: dict[str, Any], cfg: dict[str, Any], description: str | None = None) -> list[dict[str, Any]]:
    """Each dealbreaker a job has, as {"rule", "label"}, with the label a short phrase for the page, and for flags which ones, as "flags". `job` is as the
    dashboard and the queue have it, with its age, ghost marking, pay and flags worked out. `description` is the
    posting's text, which the dashboard doesn't keep on a job."""
    found = rules(cfg)
    hits: list[dict[str, Any]] = []
    title, company = job.get("title") or "", job.get("company") or ""
    body = description if description is not None else job.get("description") or ""
    text = f"{title}\n{body}"

    if found["places"]:
        # Read as Where you'll work reads a place (score.your_place), with these places as yours too, so "Kassel, DE"
        # paying in euros is in Germany, and in Germany for your "Kassel, Germany" whatever it pays.
        location, link = score.split_country(job.get("location") or "")[0], job.get("url") or ""
        yours = (*found["places"], *score._plain((cfg.get("location") or {}).get("places")))
        raw, plain, written = ([place for place in re.split(r"[|;]", each) if place.strip()]
                               for each in (location, *score._readings(location, body, link, cfg, yours)))
        matchers = score.place_matchers(found["places"])
        named = [score.matched_place(matchers, raw[at], place, written[at]) for at, place in enumerate(plain)]
        if plain and all(named):
            hits.append({"rule": "places", "label": f"Place you avoid: {', '.join(dict.fromkeys(n for n in named if n))}"})
    if found["companies"]:
        name = next((name for name, pattern in _compiled(found["companies"], False) if pattern.search(company)), None)
        if name:
            hits.append({"rule": "companies", "label": f"Employer you avoid: {name}"})
    if found["words"]:
        said = [name for name, pattern in _compiled(found["words"], False) if pattern.search(text)]
        if said:
            hits.append({"rule": "words", "label": f"Says {', '.join(map(_quoted, said[:3]))}"})
    if found["ghost_jobs"] and job.get("ghost_risk"):
        reason = job.get("ghost_reason") or ""
        hits.append({"rule": "ghost_jobs", "label": f"Possible ghost: {reason}" if reason else "Possible ghost"})
    limit = found["older_than_days"]
    if limit and job.get("age_days") is not None and job["age_days"] > limit:
        hits.append({"rule": "older_than_days", "label": f"Posted {job['age_days']} days ago, over your {limit}"})
    floor = found["min_pay"]
    currency = pay.settings(cfg)["currency"]
    if floor and job.get("pay_high") and job.get("pay_currency") == currency and job["pay_high"] < floor:
        hits.append({"rule": "min_pay", "label": f"Pays at most {pay.money(job['pay_high'], currency)}, under your "
                                                 f"{pay.money(floor, currency)}"})
    if found["contract"]:
        said_so = _contract_said(title, body)
        if said_so:
            # The whole sentence, as a flag's quote is, so a wrong hold is easy to see (#817). A title is there to read.
            quote = _quoted(said_so.group(0)) if said_so.re is CONTRACT_TITLE else f"“{score._sentence(said_so)}”"
            hits.append({"rule": "contract", "label": f"Contract or part-time: {quote}"})
    if found["flags"]:
        flagged = [flag for flag in job.get("flags") or [] if flag in found["flags"]]
        if flagged:
            quotes = score.flag_quotes(flagged, title, body, cfg)
            shown = "; ".join(f"{flag}, “{quotes[flag]}”" if flag in quotes else flag for flag in flagged)
            # The job's Overview quotes each in Before you apply, so its line there is the names alone.
            hits.append({"rule": "flags", "label": f"Flagged: {shown}", "short": f"Flagged: {'; '.join(flagged)}", "flags": flagged})
    return hits


def holds(job: dict[str, Any]) -> bool:
    """Whether a job's dealbreakers keep it from a run: it has one, and you haven't picked it."""
    return bool(job.get("dealbreakers")) and not job.get("priority")


def held_said(jobs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What a run's field report says it left alone for your dealbreakers (#606), newest first, as `line`, with the
    `jobs` it names, each `id` and `name` in the order they come, for the page to link. None when it's none. Each job
    has its hits, from check(), under "dealbreakers"."""
    if not jobs:
        return None
    named = sorted(jobs, key=lambda job: -job["id"])[:REPORT_NAMED]
    each = []
    for job in named:
        why = "; ".join(hit.get("short") or hit["label"] for hit in job["dealbreakers"])
        each.append(f"{job['company']} ({why[:1].lower()}{why[1:]})")
    if len(jobs) > len(named):
        each.append(f"{len(jobs) - len(named)} more")
    listed = each[0] if len(each) == 1 else f"{', '.join(each[:-1])} and {each[-1]}"
    return {"line": f"Held back {len(jobs)} by your dealbreakers: {listed}.",
            "jobs": [{"id": job["id"], "name": job["company"]} for job in named]}


# ---------- search.toml ----------

def _not_a_list(key: str, value) -> str:
    return store._not_a_list(f"{key} under [{TABLE}]", key, value)


def problems(cfg: dict[str, Any]) -> list[str]:
    """Settings under [dealbreakers] of the wrong kind, each as a sentence naming it. Without this, a number written
    as text or a list without its brackets would quietly hold nothing back."""
    raw = cfg.get(TABLE)
    if raw is None:
        return []
    if not isinstance(raw, dict):
        return [f"[{TABLE}] in search.toml needs to be a table: a [{TABLE}] line with its settings on the lines under it."]
    found = []
    for key in (*LISTS, "flags"):
        if key in raw and not store._is_strings(raw[key]):
            found.append(_not_a_list(key, raw[key]))
    for key in SWITCHES:
        if key in raw and not isinstance(raw[key], bool):
            found.append(f"{key} under [{TABLE}] is {json.dumps(raw[key])}, which needs to be true or false, written without quotes.")
    for key in NUMBERS:
        value = raw.get(key)
        if key in raw and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            found.append(f"{key} under [{TABLE}] is {json.dumps(value)}, which needs to be a whole number, written without "
                         "quotes. Take the line out to turn it off.")
    return found


def flag_labels(cfg: dict[str, Any]) -> list[str]:
    """The labels of the [scoring] flags, which can each be made a dealbreaker."""
    return [str(entry[0]) for entry in (cfg.get("scoring") or {}).get("flags") or []
            if isinstance(entry, list) and entry and isinstance(entry[0], str)]


def unknown_flags(cfg: dict[str, Any]) -> list[str]:
    """The flags made a dealbreaker that no flag under [scoring] is called, as when one's label was changed by hand, so
    they hold nothing back (#812). Not one of `problems`, which stop the dashboard and every save until they're fixed."""
    known = {*flag_labels(cfg), score.ELSEWHERE_FLAG, score.MAYBE_ABROAD_FLAG}
    return [flag for flag in rules(cfg)["flags"] if flag not in known]


def flags_renamed(ruled_out: list[str], was: list[Any], now: list[Any]) -> list[str]:
    """The flags made a dealbreaker, as they're called after the rows under [scoring] go from `was` to `now` on the page,
    each [label, pattern, points]. A row there is changed or taken off where it stands and a new one goes at the end, so
    the rows are matched in order: each to one with its label or its pattern, and one with neither to the row between the
    same two neighbours. So two labels swapped take their dealbreakers with them. One whose row is gone keeps its label,
    since a row taken off and another added at the end isn't a new name for it."""
    old, new = ([[str(row[0]).strip(), str(row[1])] for row in rows if isinstance(row, list) and len(row) > 1] for rows in (was, now))
    alike = [[sum(a == b for a, b in zip(one, other, strict=True)) for other in new] for one in old]
    best = [[0] * (len(new) + 1) for _ in range(len(old) + 1)]
    for i in reversed(range(len(old))):
        for j in reversed(range(len(new))):
            best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + alike[i][j])
    pairs, i, j = {-1: -1}, 0, 0
    while i < len(old) and j < len(new):
        if alike[i][j] and best[i][j] == best[i + 1][j + 1] + alike[i][j]:
            last = max(pairs)
            if i - last == j - pairs[last]:
                pairs.update({last + step: pairs[last] + step for step in range(1, i - last)})
            pairs[i] = j
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    called: list[str] = []
    for label in ruled_out:
        called += [new[j][0] for i, j in pairs.items() if i >= 0 and old[i][0] == label] or [label]
    return list(dict.fromkeys(called))


def offered(cfg: dict[str, Any]) -> list[str]:
    """The flags Settings › Dealbreakers lists: all but good news, which nobody rules a job out for, and which one wrong
    tick beside No visa sponsorship would (#639). Good news is a flag that adds points, or an offer of sponsorship at no
    cost. One you've already ticked is listed whatever it is, so you can untick it."""
    ticked = rules(cfg)["flags"]
    good = {str(entry[0]) for entry in (cfg.get("scoring") or {}).get("flags") or [] if isinstance(entry, list) and len(entry) > 2
            and isinstance(entry[2], int | float) and (entry[2] < 0 or entry[2] == 0 and phrases.names(str(entry[1])) == {"sponsors"})}
    return [label for label in flag_labels(cfg) if label not in good or label in ticked]


def warning_flags(labels: list[str], cfg: dict[str, Any]) -> list[str]:
    """Which of a job's flags you've said matter against it: one that costs points, or is a dealbreaker. Those are
    coloured as warnings and quoted in Before you apply, and the rest are marks alone (#627)."""
    points, ruled_out = score.flag_points(labels, cfg), rules(cfg)["flags"]
    return [label for label in labels if points.get(label, 0) > 0 or label in ruled_out]


def _held(cfg: dict[str, Any]) -> dict[str, Any]:
    """What the file holds under [dealbreakers], key by key, or None for a key it doesn't have."""
    raw = cfg.get(TABLE)
    return {key: raw.get(key) for key in KEYS} if isinstance(raw, dict) else dict.fromkeys(KEYS)


def _version(cfg: dict[str, Any]) -> str:
    # The flags you can pick from are part of what the page shows, so a change to them is a change here too.
    shown = {"held": _held(cfg), "flags": flag_labels(cfg)}
    return util.version(shown)


def view() -> dict[str, Any]:
    """[dealbreakers] as Settings › Dealbreakers draws it, with the flags there are to pick from."""
    cfg = tomllib.loads(settings._read())
    found = rules(cfg)
    values = {key: list(found[key]) if isinstance(found[key], tuple) else found[key] for key in KEYS}
    return {"version": _version(cfg), "editable": not store.IS_EXAMPLE, "values": values, "flags": offered(cfg),
            "currency": pay.settings(cfg)["currency"], "problems": problems(cfg)}


def _texts(raw, what: str) -> list[str]:
    """One of the lists as the page sent it, cleaned: each entry trimmed, and one already listed in another case left
    out. Raises ValueError, naming the list, for anything it can't hold."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_ITEMS:
        raise ValueError(f"{what} must be a list of at most {MAX_ITEMS}.")
    kept: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, str):
            raise ValueError(f"{what}: each entry needs to be text.")
        text = " ".join(item.split())
        if not text:
            continue
        if len(text) > MAX_TEXT or CONTROL.search(text):
            raise ValueError(f"{what}: “{text[:40]}” is too long. Keep each to {MAX_TEXT} characters.")
        if not re.search(r"\w", text):
            raise ValueError(f"{what}: “{text}” has no letters or numbers in it, so it could never match.")
        kept.setdefault(text.lower(), text)
    return list(kept.values())


def validate(raw, cfg: dict[str, Any]) -> dict[str, Any]:
    """What the page sent, as the values to save: lists, true or false, and whole numbers or None for off. Raises
    ValueError, naming the setting, for anything it can't hold."""
    if not isinstance(raw, dict):
        raise ValueError("Nothing to save.")
    cleaned: dict[str, Any] = {
        "places": _texts(raw.get("places"), "Places"),
        "companies": _texts(raw.get("companies"), "Employers"),
        "words": _texts(raw.get("words"), "Words"),
    }
    for key, label in (("ghost_jobs", "Possible ghost jobs"), ("contract", "Contract and part-time roles")):
        value = raw.get(key, False)
        if not isinstance(value, bool):
            raise ValueError(f"{label} is either on or off.")
        cleaned[key] = value
    for key, label in (("older_than_days", "Posted more than"), ("min_pay", "Pay under")):
        value = raw.get(key)
        low, high = NUMBERS[key]
        if value is None or value == "" or value == 0:
            cleaned[key] = None
        elif isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"{label} must be a whole number from {low:,} to {high:,}, or empty for off.")
        else:
            cleaned[key] = value
    flags = _texts(raw.get("flags"), "Flags")
    known = flag_labels(cfg)
    for flag in flags:
        if flag not in known:
            raise ValueError(f"“{flag}” isn't one of the flags under [scoring] in search.toml, so it can't be a dealbreaker.")
    cleaned["flags"] = flags
    return cleaned


def _writes(cleaned: dict[str, Any], held: dict[str, Any]) -> dict[str, Any]:
    """The keys a save changes, each with its new value, or None to take it out. An empty list or a switch that's off
    is written only over a key that's already there, so turning nothing on adds nothing to the file."""
    changes: dict[str, Any] = {}
    for key, value in cleaned.items():
        before = held.get(key)
        if value is None:
            if before is not None:
                changes[key] = None
        elif value in ([], False) and before is None:
            continue
        elif value != before:
            changes[key] = value
    return changes


def _with_table(text: str) -> str:
    """The text with an empty [dealbreakers] at its end, under the lines that say what it's for."""
    eol = "\r\n" if "\r\n" in text else "\n"
    return text.rstrip() + eol + eol + eol.join(HEADER) + eol


def save(body: dict[str, Any]) -> dict[str, Any]:
    """Set the dealbreakers the page sent, and leave every other line of search.toml as it was."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so dealbreakers can't be saved. Point PYRITE_HOME at your own workspace to set yours.")
    with settings._lock:
        text = settings._read()
        current = tomllib.loads(text)
        if body.get("version") != _version(current):
            raise settings.Conflict("Your dealbreakers changed after you opened them, so nothing was saved. Reload Settings to see the latest.")
        changes = _writes(validate(body.get("dealbreakers"), current), _held(current))
        if not changes:
            return view()
        updated = text if isinstance(current.get(TABLE), dict) else _with_table(text)
        for key, value in changes.items():
            updated = tomledit.delete_value(updated, TABLE, key) if value is None else tomledit.set_value(updated, TABLE, key, value)
        from . import profile  # Here, since profile imports this module for its summary.
        if confirm.file_only("config", text, updated) or confirm.loosening("config", text, updated):
            raise ValueError("That would loosen a check on what drafts may say, which this tab never does. Nothing was saved.")
        problems_found = store.config_problems(tomllib.loads(updated))
        if problems_found:
            raise ValueError(f"{problems_found[0]} Nothing was saved.")
        profile.keep({"config": text}, "Changed dealbreakers on the Settings tab")
        settings._write(store.CONFIG_PATH, updated)
    return view()


# ---------- what they hold back ----------

def _as_shown(row, cfg: dict[str, Any], today: date) -> dict[str, Any]:
    """A job with what the checks read worked out, as the dashboard has it: its age and ghost marking, the top of its
    pay range and its flags. Pay is read without comparing it with other postings, which no check needs."""
    job = store.job_dict(row, include_description=True)
    job.update(score.freshness(dict(row), cfg, today))
    job["flags"] = score.flags_now(job["flags"], row["title"], row["description"], cfg)
    found = pay.parse(signals.comp_for(dict(row)))
    job["pay_high"], job["pay_currency"] = (round(found.high), found.currency) if found else (None, None)
    return job


def preview(conn, cfg: dict[str, Any], raw) -> dict[str, Any]:
    """What the dealbreakers the page has now, saved or not, would hold back among the jobs a run could judge or write:
    how many in all and by rule, and the first PREVIEW_NAMED of them, Being tailored first, each with why. With notes on
    how a place is read where its code could be a US state's or a country's, as Where you'll work gives them."""
    trial = {**cfg, TABLE: {key: value for key, value in validate(raw, cfg).items() if value is not None}}
    today = date.today()
    marks = ", ".join("?" * len(STATUSES))
    rows = conn.execute(f"SELECT * FROM jobs WHERE status IN ({marks}) AND applied_at IS NULL", STATUSES).fetchall()
    held, by_rule = [], dict.fromkeys(KEYS, 0)
    counts = {"prospects": 0, "tailoring": 0}
    for row in rows:
        counts["prospects" if row["status"] == "new" else "tailoring"] += 1
        job = _as_shown(row, cfg, today)
        hits = check(job, trial)
        if not hits:
            continue
        for rule in {hit["rule"] for hit in hits}:
            by_rule[rule] += 1
        held.append({"id": job["id"], "company": job["company"], "title": job["title"], "status": job["status"],
                     "picked": bool(job.get("priority")), "score": job.get("score") or 0, "labels": [hit["label"] for hit in hits]})
    held.sort(key=lambda job: (job["status"] == "new", -job["score"]))
    return {"total": len(held), "prospects": sum(job["status"] == "new" for job in held),
            "tailoring": sum(job["status"] != "new" for job in held), "picked": sum(job["picked"] for job in held),
            "by_rule": by_rule, "jobs": held[:PREVIEW_NAMED], "of": counts,
            "notes": score.code_notes(list(trial[TABLE].get("places") or []))}


def summary(cfg: dict[str, Any]) -> tuple[bool, str]:
    """For the Profile tab's What to avoid: whether any is set, and what they are in a few words."""
    found = rules(cfg)
    said = []
    if found["places"]:
        said.append(f"{len(found['places'])} place{'' if len(found['places']) == 1 else 's'}")
    if found["companies"]:
        said.append(f"{len(found['companies'])} employer{'' if len(found['companies']) == 1 else 's'}")
    if found["words"]:
        said.append(f"{len(found['words'])} word{'' if len(found['words']) == 1 else 's'} or phrase{'' if len(found['words']) == 1 else 's'}")
    if found["ghost_jobs"]:
        said.append("possible ghosts")
    if found["older_than_days"]:
        said.append(f"posted over {found['older_than_days']} days ago")
    if found["min_pay"]:
        said.append(f"pay under {pay.money(found['min_pay'], pay.settings(cfg)['currency'])}")
    if found["contract"]:
        said.append("contract and part-time roles")
    # One no flag is called now holds nothing back, so it isn't said to. The health check names it (#812).
    unknown = unknown_flags(cfg)
    flags = [flag for flag in found["flags"] if flag not in unknown]
    if flags:
        said.append(f"flagged {', '.join(flags)}")
    if not said:
        return False, "None set: every job your filters keep can be judged and tailored"
    text = ", ".join(said)
    return True, text[0].upper() + text[1:]
