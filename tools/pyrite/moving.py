"""Which jobs outside your area are close matches: worth a look though you'd have to move for them.

The Score can't say. Its points for the words you listed stop at a cap, so most far jobs that match at all tie near the
top. This counts every one of those words, asks for the senior word your role type wants, and reads what the posting says
of moving. It says only what the posting asks for, never that you have it or would be hired. It's read when a job is
shown or a run's line is made, and never stored, so it drops no job and changes no score."""
import re
from functools import lru_cache
from typing import Any

from . import score

HELPS, LOCAL_ONLY, SILENT = "helps", "local_only", "silent"
# The share of the points your listed words could give, counted up to the Score's cap, that makes a close match, and the
# lesser share for a role type whose title needs no senior word, such as a program manager's, since those postings hold fewer
# of the words. Set on one real search, where it takes under half of the far jobs that pass the filters.
CLOSE, CLOSE_FOR_LEADS = 0.8, 0.4
MAX_READ = 60_000  # Nobody writes a posting this long, and the rest would only slow the page.

_BREAK = re.compile(r"\n|(?<=[.!?;])\s+")
_ABOUT = re.compile(r"relocat|\blocal\b|\b(?:live|living|reside|residing)\b", re.I)
_NO = r"(?:no|not|without|never|cannot|unable|(?:do|does|will|is|are|ca|wo)n['’]?t)"
_MOVE = r"relocat(?:ion|e|ing)\b"
_AID = r"(?:assistance|support|packages?|benefits?|bonus(?:es)?|stipends?|reimbursements?|allowances?|expenses|costs|help)"
# The sentence is the product's or the job's work, not an offer to you.
_WORK = re.compile(rf"\b(?:administer|manage|process|coordinate|handle|oversee)\w*\s+(?:[\w-]+\s+){{0,3}}{_MOVE}"
                   rf"|\brelocation (?:administration|{_AID} (?:programs?|vendors?|software))\b", re.I)
# What may stand between "relocation" and its "not". "If not already local" is about you, and "not a remote position and will
# require relocation" about the job.
_BETWEEN = rf"(?:\s+(?:{_AID}|or|and|visa|sponsorship|housing|will|is|are|can|may|would|be|currently|at this time))*"
_REFUSED = re.compile(
    rf"\b{_NO}\b(?!\s+(?:limited|only|local\b))(?:(?!requir|must\b|willing|remote)[^.\n]){{0,60}}\brelocation\b"
    rf"|\brelocation\b{_BETWEEN}\s*(?:[:–-]\s*(?:no|none|n/a)\b|{_NO}\b(?!\s+(?:limited|only|required|necessary|needed|mandatory)))", re.I)
_LOCALS = re.compile(
    r"\blocal (?:candidates?|applicants?)(?: are)? (?:only|required|needed)\b"
    r"|\bonly (?:consider\w*|accept\w*|hir\w+|open to|for)?\s?"
    r"(?:local (?:candidates?|applicants?)|(?:candidates?|applicants?|people) (?:who )?(?:live|reside|living|residing))\b"
    r"|\b(?:candidates?|applicants?|you) must (?:already |currently )?be local\b"
    r"|\bmust (?:already|currently) (?:live|reside|be (?:local|living|residing))\b", re.I)
_OFFERED = re.compile(
    rf"\brelocation {_AID}\b"
    rf"|\b(?:offer|provide|cover|pay|paid|subsidi[sz]e|reimburse|assist with|help with|support|eligible for|open to)\w*\s+(?:for\s+)?(?:your\s+|the\s+)?{_MOVE}"
    rf"|\bhelp you {_MOVE}|\brelocation\s*[:–-]\s*(?:yes|provided|available|offered|may be|eligible|paid|assist)"
    r"|\brelocation (?:is |may be |will be |can be )?(?:provided|available|offered|covered|paid|negotiable)\b", re.I)
_BULLET = re.compile(r"^[\s\-*•·–—]+")


def _sentences(text: str):
    """The sentences of a posting that speak of moving or of living somewhere, which are few."""
    for said in _BREAK.split(text[:MAX_READ]):
        if _ABOUT.search(said):
            yield said[:600]


@lru_cache(maxsize=4096)
def _reads(text: str) -> tuple[str, str, bool]:
    """What the posting says of moving, the sentence that says it, and whether it's local people it wants, rather than
    only that a move isn't paid for."""
    helps = refused = ""
    for said in _sentences(text):
        quote = _BULLET.sub("", " ".join(said.split()))[:score.QUOTE_LIMIT * 2]
        if _LOCALS.search(said):
            return LOCAL_ONLY, quote, True
        if _WORK.search(said):
            continue
        if _REFUSED.search(said):
            refused = refused or quote
        elif _OFFERED.search(said):
            helps = helps or quote
    return (LOCAL_ONLY, refused, False) if refused else (HELPS, helps, False) if helps else (SILENT, "", False)


def employer(description: str | None) -> dict[str, str]:
    """Whether the posting says its employer helps people move, wants someone local or won't pay for a move, or says
    nothing either way, with its sentence. A posting that says you must move is open to people who would."""
    says, quote, _ = _reads(description or "")
    return {"says": says, "quote": quote}


def worth_moving(job: dict[str, Any], description: str | None, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """For a job outside your area, whether it's a close match, why, what counts against it and what its employer says of
    moving. None for any other job, which needs no move."""
    if job.get("location_kind") != score.ELSEWHERE:
        return None
    title, text = job.get("title") or "", description or ""
    says, quote, wants_local = _reads(text)
    wants_level = any(track.get("needs_level") for track in score._tables(cfg.get("track")) if track.get("name") == job.get("track"))
    # A pattern that can't be read is named on Needs you, and passed over here so the page still opens.
    words = [row for row in score._scoring(cfg, "keywords") if len(row) == 2 and score._compiles(str(row[0]))]
    hits, points, most = score.asks_for(f"{title}\n{text[:MAX_READ]}", {"scoring": {"keywords": words}})
    enough = most > 0 and points >= most * (CLOSE if wants_level else CLOSE_FOR_LEADS)

    things = f"{len(hits)} thing{'' if len(hits) == 1 else 's'} you listed"
    why = [f"asks for {things}"] if enough else []
    if says == HELPS:
        why.append("says it helps you move")
    against = []
    if says == LOCAL_ONLY:
        against.append({"label": "Wants local candidates" if wants_local else "Won't pay for a move", "detail": quote})
    if wants_level and not score.level(title, cfg):
        against.append({"label": "No senior word in the title", "detail": title})
    points_off = score.flag_points([str(row[0]) for row in score._scoring(cfg, "flags") if row], cfg)
    for label, sentence in score._flags_in(title, text, cfg).items():
        # Being told to move is what this is for, so it's no mark against a job you'd move for.
        if sentence is not None and points_off.get(label, 0) > 0 and not re.search("relocat", f"{label} {sentence}", re.I):
            against.append({"label": label, "detail": sentence})
    if not enough:
        against.append({"label": "Asks for less of what you listed", "detail": f"Asks for {things}. A close match asks for more."})
    return {"close": not against, "why": why, "against": against, "employer": {"says": says, "quote": quote}}
