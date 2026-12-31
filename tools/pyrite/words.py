"""What the commands a person runs say on a terminal: the same results their JSON gives, in a few lines of words.

JSON stays the form for the daily run, scripts and anything else that reads a command's output through a pipe, so
these are only printed to a terminal. There, Python writes through the console itself, so a dash or an accent shows
as it is, even in Windows PowerShell 5.1, which would decode piped output with the console's code page instead.
Text from a job board can carry terminal control codes, so every string that came from outside goes through `plain`.
"""
import re
from typing import Any

from . import checks, runstop

# Everything below a space except tab and newline, and DEL with the C1 codes after it. That covers ESC and CSI,
# which start the sequences that move the cursor, clear the screen or retitle the window.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
# How many new postings `discover` names before it points at `pyrite queue`.
NAMED = 10
REJECTED = {"title": "by title", "location": "by location", "score": "below the score floor", "not_open": "not openings",
            "scam": "with a scam's tells", "expired": "past their deadline"}


# The same for one prospect your filters stopped taking, after "Left out by your filters: ".
LEFT_OUT = {"title": "title", "location": "location", "score": "score", "not_open": "not an opening", "scam": "a scam's tells",
            "expired": "past its closing date"}
# What the posting of one left out for its wording reads as, after "reads as ", for the list on Sources (#775).
READS_AS = {"not_open": "no opening", "scam": "a scam", "expired": "past its closing date"}


def left_out_by(reason: str) -> str:
    """Why one prospect is left out, in a line, from its `left_out`."""
    return f"Left out by your filters: {LEFT_OUT.get(reason, reason.replace('_', ' '))}"


def plain(text) -> str:
    """Text that's safe to print on a terminal: it can't move the cursor, clear the screen or retitle the window."""
    return CONTROL.sub("", "" if text is None else str(text))


def plural(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def left_out(reasons: dict[str, int]) -> str:
    """Why the filters left postings out, most first, as "1,100 by title, 60 by location and 20 below the score
    floor". Empty when they left none out."""
    order = list(REJECTED)
    ranked = sorted(((reason, count) for reason, count in reasons.items() if count),
                    key=lambda item: (-item[1], order.index(item[0]) if item[0] in order else len(order)))
    parts = [f"{count:,} {REJECTED.get(reason, 'for another reason')}" for reason, count in ranked]
    return f"{', '.join(parts[:-1])} and {parts[-1]}" if len(parts) > 1 else "".join(parts)


def _sentence(text: str) -> str:
    """A capital first letter and a full stop, leaving the rest as it was: str.capitalize would lowercase a name in it."""
    return f"{text[:1].upper()}{text[1:]}."


def _ago(hours: float) -> str:
    if hours < 1:
        return "under an hour ago"
    if hours < 48:
        return f"{plural(round(hours), 'hour')} ago"
    return f"{plural(round(hours / 24), 'day')} ago"


def near_unread(companies: list[str]) -> str:
    """The Workday sites whose jobs near you weren't all read (sources.workday_near)."""
    named = [plain(name) for name in sorted(companies)[:3]] + ([f"{len(companies) - 3:,} more"] if len(companies) > 3 else [])
    who = named[0] if len(named) == 1 else f"{', '.join(named[:-1])} and {named[-1]}"
    return f"Not every job near you at {who} could be read. What was read is in, and the next check tries again."


TRIED_AGAIN = "The next board check tries again."


def _titles(titles: list[str], count: int, most: int) -> str:
    """Up to `most` of `count` postings by title, as "Firmware Engineer; Controls Lead; and 2 more"."""
    named = [plain(title) or "one with no title" for title in titles[:most]]
    return "; ".join([*named, *([f"and {count - len(named):,} more"] if count > len(named) else [])])


def missed_names(found: dict[str, Any], most: int = NAMED) -> str:
    """The postings that fit a board check couldn't read on one board, by title."""
    return f"Not read: {_titles(found['titles'], found['count'], most)}." if found.get("count") and most else ""


def unsaved(found: dict[str, Any], most: int = NAMED) -> str:
    """The postings a board check read on one board and couldn't save, by title."""
    count = found.get("unsaved")
    return f"{plural(count, 'posting')} couldn't be saved: {_titles(found['unsaved_titles'], count, most)}." if count else ""


def garbled(found: dict[str, Any], most: int = NAMED) -> str:
    """The postings a board sent one check with a part missing or of the wrong kind, by title."""
    count = found.get("garbled")
    return (f"{plural(count, 'posting')} couldn't be read, since the board sent part of {'it' if count == 1 else 'each'} wrong: "
            f"{_titles(found['garbled_titles'], count, most)}.") if count else ""


def others_unread(found: dict[str, Any], most: int = NAMED) -> str:
    """The postings a board check would have kept only for what they ask for (score.other_title), and couldn't read, by title."""
    count = found.get("others")
    return (f"{plural(count, 'more posting')} with {'a title' if count == 1 else 'titles'} none of your role types takes "
            f"{'was' if count == 1 else 'were'} not read: {_titles(found['others_titles'], count, most)}.") if count else ""


def missed(found: dict[str, Any], names: int = NAMED) -> str:
    """The postings on one board a check couldn't take in: the ones that fit whose text it couldn't read
    (discover._missed), how many and why, with up to `names` of their titles, the ones the board sent wrong, and the ones it
    couldn't save."""
    if not found.get("count"):
        return " ".join(filter(None, (garbled(found, names), unsaved(found, names), others_unread(found, names))))
    late, one = found["late"], found["of"] == 1
    said = (f"{found['count']:,} of {plural(found['of'], 'posting')} that fit{'s' if one else ''} by title and place couldn't be read. "
            f"{found['why']}")
    if late:
        said += f" The board check's time limit came before {f'{late:,} of them' if found['why'] else 'it got to them'}."
    rest = (garbled(found, names), unsaved(found, names), others_unread(found, names)) if names else ()
    return " ".join(filter(None, (said.replace("  ", " ").strip(), missed_names(found, names), *rest)))


def boards_missed(boards: list[dict[str, Any]]) -> str:
    """The same for each board of a check, for its summary."""
    said = [f"{plain(board['company'])}: {missed(board, names=3)}" for board in boards[:3]]
    if len(boards) > 3:
        said.append(f"So it was at {plural(len(boards) - 3, 'more board')}, which the Sources tab names.")
    return " ".join([*said, TRIED_AGAIN])


def check_stopped(stats: dict[str, Any]) -> str:
    """What a board check you stopped (#790) says of the boards, and of your prospects if it scored them again first. Nothing
    of what the filters leave out or what came down, which it can't know."""
    said = (f"{runstop.SAID}, with {stats['reached']:,} of {plural(stats['sources'], 'board')} read: {plural(stats['postings'], 'posting')}, "
            f"{stats['new']:,} new" + (f", {stats['failed']:,} failing" if stats["failed"] else "") + ". The next check reads them all.")
    return " ".join(filter(None, (said, drafts_closed(stats["drafts_closed"]) if stats.get("drafts_closed") else "",
                                  rescored(stats.get("rescored")), stats.get("rescore_put_off"))))


def discover(stats: dict[str, Any], new_jobs: list[dict[str, Any]]) -> str:
    """A board check in two or three lines, then the best of what it found. `new_jobs` holds each new job's id, company, title and score."""
    if stats.get("stopped"):
        return "\n".join([check_stopped(stats), *_best_new(new_jobs)])
    read = f"Read {stats['postings']:,} postings from {plural(stats['sources'], 'source')}"
    if stats.get("partial"):
        read += " picked with --only"
    if stats.get("failed"):
        read += f", {stats['failed']:,} of them failing"
    rejected = {reason: count for reason, count in stats.get("rejected", {}).items() if count}
    line = f"{read}. {stats['new']:,} new"
    if rejected:
        reasons = ", ".join(f"{count:,} {REJECTED.get(reason, reason)}" for reason, count in rejected.items())
        line += f", {sum(rejected.values()):,} filtered out ({reasons})"
    lines = [line + "."]
    # A check counts only the postings it met for the first time, and passes over the ones it left out before. So
    # after the first check, what the filters leave out in all is said as well.
    out = stats.get("left_out") or {}
    if sum(out.values()) > sum(rejected.values()):
        lines.append(f"In all, your filters leave out {sum(out.values()):,} of the {stats['postings']:,} listed: {left_out(out)}.")
    moved = [f"{plural(stats[key], what)} {verb}" for key, what, verb in (
        ("closed", "posting", "came down"), ("links_gone", "job", "closed for a dead link"),
        ("reposted", "posting", "reposted"), ("redated", "posting", "re-dated"),
        ("ghosted", "application", "marked ghosted"), ("expired", "prospect", "passed on after a deadline went by"),
    ) if stats.get(key)]
    if moved:
        lines.append(_sentence(", ".join(moved)))
    if stats.get("drafts_closed"):
        lines.append(drafts_closed(stats["drafts_closed"]))
    if stats.get("links_doubted"):
        lines.append(links_doubted(stats["links_doubted"]))
    lines += again(stats)
    if stats.get("missed"):
        lines.append(boards_missed(stats["missed"]))
    if stats.get("near_unread"):
        lines.append(near_unread(stats["near_unread"]))
    if moves := rescored(stats.get("rescored")):
        lines.append(moves)
    if stats.get("rescore_put_off"):
        lines.append(stats["rescore_put_off"])
    if stats.get("unmeasured"):
        lines.append(f"{stats['unmeasured']} Places were judged by name alone, and the next check tries again.")
    return "\n".join(lines + _best_new(new_jobs))


def _best_new(jobs: list[dict[str, Any]]) -> list[str]:
    best = sorted(jobs, key=lambda job: (-(job["score"] or 0), job["id"]))
    more = [f"And {len(best) - NAMED:,} more. `pyrite queue` lists what's waiting, best first."] if len(best) > NAMED else []
    return [f"New: #{job['id']} {plain(job['company'])}, {plain(job['title'])} (score {job['score']})" for job in best[:NAMED]] + more


def again(stats: dict[str, Any]) -> list[str]:
    """The postings left out before that a board check read again, and why, a sentence for each reason. The terminal, the
    dashboard and a check started from it all say these."""
    said = []
    for key, before, why in (("read_again", "", "as your filters changed"), ("rules_again", "", "as Pyrite's own rules changed"),
                             ("read_untitled", " Pyrite kept titles", "so today's filters judged {}")):
        if count := stats.get(key):
            one = count == 1
            said.append(f"{plural(count, 'posting')} left out before{before} {'was' if one else 'were'} read again, "
                        f"{why.format('it' if one else 'them')}.")
    return said


def _no_longer(count: int) -> str:
    return f"that no longer {'passes' if count == 1 else 'pass'}"


def _again(count: int) -> str:
    return f"that {'passes' if count == 1 else 'pass'} again"


def rescored(result: dict[str, Any] | None, names: int = NAMED) -> str:
    """What a board check's own rescore did, naming the prospects it left out, or "" when there was none, or no score moved and no
    prospect came or went."""
    if not result:
        return ""
    moved = result.get("moved", result["kept"])
    if not moved and not result["dropped"] and not result.get("back"):
        return ""
    settings = result.get("settings") and result.get("from") == result.get("to")
    said = [("Your search settings changed since the prospects were scored" if settings else "Scoring changed in this version")
            + (f", so {plural(moved, 'prospect')} got new scores." if moved else ".")]
    if dropped := result["dropped"]:
        named = result["removed"][:names] + ([f"{len(result['removed']) - names} more"] if len(result["removed"]) > names else [])
        said.append(f"Left out {plural(dropped, 'prospect')} {_no_longer(dropped)}: {plain('; '.join(named))}.")
    if back := result.get("back"):
        said.append(f"Brought back {plural(back, 'prospect')} {_again(back)}.")
    if held := result.get("held"):
        said.append(f"Kept {plural(held, 'prospect')} you've acted on {_no_longer(held)}.")
    if result.get("backup"):
        said.append(f"The database from before is in data/backups/{result['backup']}.")
    return " ".join(said)


def links_doubted(companies: list[str]) -> str:
    """The employers whose every link asked about was dead, for what looks like the site's own reasons."""
    return (f"Every link asked about at {', '.join(plain(company) for company in companies)} says its page is gone, all at once, "
            "so the site may have moved or be down. No job was closed for it.")


def drafts_closed(jobs: list[dict[str, Any]]) -> str:
    """The ready drafts a board check closed, by name, since each was waiting for you to send it."""
    said = "; ".join(f"#{job['id']} {plain(job['company'])}, {plain(job['title'])}" for job in jobs[:NAMED])
    more = f"; and {len(jobs) - NAMED:,} more" if len(jobs) > NAMED else ""
    return (f"Closed with a draft ready, since the posting is gone: {said}{more}. "
            f"{'It keeps its draft' if len(jobs) == 1 else 'They keep their drafts'}, and Reopen on Closed puts {'it' if len(jobs) == 1 else 'one'} back.")


def rescore(result: dict[str, Any]) -> str:
    """What `rescore` did to the prospects, naming the ones it left out."""
    held, back = result.get("held", 0), result.get("back", 0)
    total = result["kept"] + result["dropped"] + held + back
    line = (f"Applied your filters again to {plural(total, 'prospect')}. "
            f"Kept {result['kept']:,} with new scores, left out {result['dropped']:,} {_no_longer(result['dropped'])}")
    if back:
        line += f", brought back {back:,} {_again(back)}"
    if held:
        line += f", and kept {held:,} you've acted on {_no_longer(held)}"
    removed = result.get("removed", [])
    lines = [line + "."] + [f"Left out: {plain(name)}" for name in removed[:NAMED]]
    if len(removed) > NAMED:
        lines.append(f"And {len(removed) - NAMED:,} more, all under Closed.")
    return "\n".join(lines)


def _queue_line(job: dict[str, Any]) -> str:
    where = f", {plain(job['location'])}" if job.get("location") else ""
    said = [f"score {job['score']}"]
    if job.get("age_days") is not None:
        age = job["age_days"]
        said.append("posted today" if age == 0 else "posted yesterday" if age == 1 else f"posted {plural(age, 'day')} ago")
    if job.get("priority"):
        said.append("your pick")
    elif job.get("added"):
        said.append("added by you")
    if job.get("fit"):
        said.append(f"fit {job['fit']}")
    if job.get("is_new") and job.get("age_days") is None:
        # A new listing, which the age says already when there is one. "new" alone would read as the status.
        said.append("posted recently")
    if job.get("ghost_risk"):
        said.append(f"possible ghost: {plain(job['ghost_reason'])}")
    if job.get("unconfirmed"):
        said.append("not rechecked by the latest board check")
    if job.get("scam_signs"):
        said.append(f"scam signs: {plain(', '.join(job['scam_signs']))}")
    if job.get("dealbreakers"):
        # Only a job you picked is in line with one, since picking it overrides them.
        said.append(f"dealbreakers your pick overrides ({plain('; '.join(hit['label'] for hit in job['dealbreakers']))})")
    return f"  #{job['id']} {plain(job['company'])}, {plain(job['title'])}{where}. {_sentence('; '.join(said))}"


def queue(data: dict[str, Any]) -> str:
    """`pyrite queue` for a person: when the boards were last read, then each list, best first."""
    hours = data["hours_since_sweep"]
    lines = [f"The last full board check finished {_ago(hours)}." if hours is not None
             else "No full board check has finished yet. `pyrite sweep` runs one."]
    failing = data["failing_sources"]
    if failing:
        names = ", ".join(plain(source["company"]) for source in failing)
        lines.append(f"{plural(len(failing), 'source')} failing: {names}. `pyrite sources` tests them.")
    for heading, jobs, none in (("To judge", data["to_triage"], "Nothing to judge."),
                                ("To tailor", data["to_tailor"], "Nothing to tailor.")):
        lines.append(f"{heading}, best first:" if jobs else none)
        lines += [_queue_line(job) for job in jobs]
    if data["stopped_retrying"]:
        ids = ", ".join(f"#{job_id}" for job_id in data["stopped_retrying"])
        lines.append(f"Stopped retrying after failing the fact check too often: {ids}.")
    unchecked = data.get("to_check_again") or []
    if unchecked:
        ids = ", ".join(f"#{job_id}" for job_id in unchecked[:NAMED])
        more = f" and {len(unchecked) - NAMED:,} more" if len(unchecked) > NAMED else ""
        lines.append(f"Blocked before the fact check was updated, so the next run checks them again first: {ids}{more}.")
    yours = data.get("left_to_you") or []
    if yours:
        ids = ", ".join(f"#{job_id}" for job_id in yours[:NAMED])
        more = f" and {len(yours) - NAMED:,} more" if len(yours) > NAMED else ""
        lines.append(f"Left to you to judge: {ids}{more}. To do on the dashboard says why.")
    held = data.get("held_back") or []
    if held:
        ids = ", ".join(f"#{job_id}" for job_id in held[:NAMED])
        more = f" and {len(held) - NAMED:,} more" if len(held) > NAMED else ""
        lines.append(f"Held back by your dealbreakers: {ids}{more}. Settings › Dealbreakers on the dashboard says why.")
    return "\n".join(lines)


# Each status as the dashboard's rail and board name it.
STATUS_NAMES = {"new": "Prospect", "shortlisted": "Being tailored", "needs_fix": "Being tailored", "ready": "Ready to send",
                "applied": "Waiting to hear", "responded": "Replied"}
# Each kind of event in a job's timeline, in words. A move to a status says it by the name the rail and the board use.
# The dashboard's panel is sent these with each event. A kind not here reads as its own name, without the underscores.
EVENT_NAMES = {
    "new": "Back among prospects", "left_out": "Left out by your filters", "let_in": "Your filters take it again",
    "kept_anyway": "You kept it",
    "found": "Found", "shortlisted": "Picked to tailor", "needs_fix": "Needs a fix",
    "ready": "Ready to send", "applied": "Applied", "responded": "Replied", "interviewing": "Interviewing", "offer": "Offer",
    "accepted": "Accepted", "rejected": "Rejected", "ghosted": "Ghosted", "withdrawn": "Withdrew", "passed": "Passed",
    "closed": "Closed", "sent_copy": "Sent copy", "sent_changes_acknowledged": "Said the changed files are fine",
    "reply_detected": "Possible reply in your mail", "reply_dismissed": "Dismissed a possible reply",
    "read_as_receipt": "Read as a receipt", "came_before": "Came before you logged this", "may_be_about": "Mail that may be about this",
    "may_be_about_dismissed": "Dismissed mail that may be about this", "reached_out": "Reached out",
    "tailor_requested": "Asked to tailor it next", "reposted": "Reposted", "redated": "Re-dated", "linked": "Linked to the live posting",
    "listing_moved": "Follows another listing of it", "closing_moved": "Closing date moved", "posting_changed": "The posting changed",
    "other_spelling": "Employer's name spelled two ways",
    "posting_down": "Posting came down", "posting_up": "Posting back up", "offer_terms": "Offer terms", "next_action": "Next step",
    "fill_sheet": "Wrote the fill sheet", "superseded": "Old-name documents put aside",
    "polished": "Polished", "retried": "Asked Claude again", "triage_failed": "Judging failed", "tailor_failed": "Tailoring failed",
    "no_verdict": "No clear verdict", "no_text": "No text to judge",
    "limit_cut": "Next try left for the next run",
    "profile_change_accepted": "Took a change to your profile", "profile_changed": "Profile changed during a run",
    # A rewrite's done and failed kinds are shared by all three; the detail says which document it was.
    "refresh_started": "Resume rewrite started", "refresh_letter_started": "Cover letter rewrite started",
    "draft_again_started": "Draft again started", "refresh_done": "Rewrite finished", "refresh_failed": "Rewrite failed",
    "draft_edited": "Edited the draft by hand", "line_confirmed": "Confirmed a line as honest",
    "finding_allowed": "Allowed a finding", "finding_unallowed": "Stopped allowing a finding", "term_approved": "Approved a term",
    "answers_started": "Drafting answers to the form's questions",
    "answers_done": "Answers to the form's questions drafted", "answers_failed": "Answers to the form's questions failed",
    "note_started": "Picking facts for a note", "note_done": "Facts picked for a note", "note_failed": "Picking facts for a note failed",
    "prep_started": "Interview prep started", "prep_done": "Interview prep written", "prep_failed": "Interview prep failed",
    "autofill_started": "Autofill started", "autofill_done": "Autofill done", "autofill_failed": "Autofill failed",
    "gap_answered": "Answered a gap", "gap_reopened": "Put a gap back in triage", "gap_seen": "Kept the draft after a gap",
    "terms_blocked": "The assay blocked terms", "work_search": "Work search record", "recorded_twice": "Recorded twice",
    "edited": "Edited", "undone": "Undone", "round_added": "Interview round added", "round_removed": "Interview round taken off",
    "round_moved": "Interview round moved",
    "person_added": "Person added", "person_removed": "Person taken off",
}


def status_name(status: str, left_out: str | None = None) -> str:
    """A status in words. `left_out` is the job's own, for one that's passed over by your filters rather than by you."""
    if left_out:
        return "Left out by your filters"
    return STATUS_NAMES.get(status) or status.replace("_", " ").capitalize()


def event_name(kind: str) -> str:
    return EVENT_NAMES.get(kind) or kind.replace("_", " ").capitalize()


def job(data: dict[str, Any], description: str = "", events: list[dict[str, Any]] | None = None) -> str:
    """A job for a person at a terminal: what it is and where, its link, what you and the filters know about it, the
    posting's text, and its timeline, oldest first. Whatever came from a board goes through `plain`, so it can't send
    the terminal control codes. Piped, `pyrite job` prints JSON with the board's part fenced off as data instead."""
    lines = [f"Job {data['id']}: {plain(data.get('title'))}" + (f" at {plain(data['company'])}" if data.get("company") else "")]
    where = [plain(part) for part in (data.get("location"), data.get("workplace"), data.get("comp")) if part]
    if where:
        lines.append(" · ".join(where))
    if data.get("url"):
        lines.append(plain(data["url"]))
    said = [status_name(data["status"], data.get("left_out")), f"score {data['score']}"]
    if data.get("track"):
        said.append(f"role type {plain(data['track'])}")
    if data.get("priority"):
        said.append("your pick")
    elif data.get("added") and str(data.get("track") or "").lower() != "added by you":
        said.append("added by you")  # Unless its role type says so already, as one no role type takes does.
    lines.append(f"{', '.join(said)}.")
    if data.get("fit"):
        reason = f": {plain(data['fit_reason'])}" if data.get("fit_reason") else "."
        lines.append(f"Fit {data['fit']}{reason}")
    if data.get("app_folder"):
        lines.append(f"Folder: {plain(data['app_folder'])}")
    if data.get("applied_at"):
        lines.append(f"Applied on {data.get('applied_day') or data['applied_at'][:10]}.")
    if data.get("next_action"):
        when = f" on {data['next_action_date']}" if data.get("next_action_date") else ""
        lines.append(f"Next: {plain(data['next_action'])}{when}.")
    if data.get("notes"):
        lines.append(f"Notes: {plain(data['notes'])}")
    if description.strip():
        lines += ["", plain(description.strip())]
    if events:
        lines += ["", "Timeline:"]
        lines += [f"  {event['day']}  {event_name(event['kind'])}" + (f": {plain(event['detail'])}" if event.get("detail") else "")
                  for event in events]
    return "\n".join(lines)


def _flagged_lines(at: dict[str, Any] | None) -> list[str]:
    """The lines under a finding that put each number and term it lists on its line, and say which can't be (#531)."""
    if not at:
        return []
    lines = [f"      {value['value']}: {at['file']} line {line['line']}: {plain(line['text'])}"
             for value in at["values"] for line in value["lines"]]
    if at.get("unplaced"):
        lines.append(f"      {', '.join(at['unplaced'])}: {at['why']}.")
    return lines


def check(report: dict[str, Any], where: list[dict[str, Any] | None] | None = None,
          warned: list[dict[str, Any] | None] | None = None) -> str:
    """The assay's verdict: whether it passed, each error and warning on a line of its own, and which drafter built the
    files. `where` and `warned`, checks.flagged_where's for the errors and the warnings, put each number and term a
    finding lists on its line (#531)."""
    errors, warnings = report["errors"], report["warnings"]
    lines = ["The assay passed this draft." if report["ok"] else f"The assay blocked this draft: {plural(len(errors), 'problem')} to fix."]
    for error, at in zip(errors, where or [None] * len(errors), strict=True):
        lines.append(f"  - {plain(error)}")
        lines += _flagged_lines(at)
    if warnings:
        lines.append(f"{plural(len(warnings), 'warning')}, which don't block it:")
        for warning, at in zip(warnings, warned or [None] * len(warnings), strict=True):
            lines.append(f"  - {plain(warning)}")
            lines += _flagged_lines(at)
    fine = report.get("allowed") or []
    if fine:
        lines.append(f"{plural(len(fine), 'finding')} you allowed:")
        lines += [f"  - {plain(row['finding'])}\n      Your reason: {plain(row['reason'])}" for row in fine]
    overlap = report.get("overlap") or {}
    if overlap.get("pct") is not None:
        wanted = overlap.get("wanted", len(overlap["covered"]) + len(overlap["missing"]))  # A check from before it was kept has none.
        lines.append(f"The resume uses {len(overlap['covered'])} of the posting's {wanted} skill terms ({overlap['pct']}%).")
    # The drafter is worth naming only when it's an older one. Before sending, the warning to rebuild already says so.
    older = checks.older_drafters(report)
    if "sent_drafter" in report:
        if older:
            lines.append(f"Sent with drafter {' and '.join(older)}. What was sent is the record, so it isn't rebuilt.")
        elif not report["sent_drafter"]:
            lines.append("A copy of what was sent is kept in its sent folder, so it isn't rebuilt.")
    return "\n".join(lines)


def _totals(label: str, totals: dict[str, Any]) -> str:
    failed = f", {totals['failed']:,} failed" if totals["failed"] else ""
    return (f"  {label}: {plural(totals['runs'], 'Claude call')}{failed}, {totals['minutes']:g} minutes, "
            f"{totals['input_tokens']:,} tokens in and {totals['output_tokens']:,} out, ${totals['cost_usd']:.2f}")


def usage(data: dict[str, Any]) -> str:
    """`pyrite usage` for a person: the Claude calls Pyrite made, this week, all time and by kind. Each time Pyrite asks
    Claude is one call, as the dashboard's estimates and field report count them."""
    if not data["all"]["runs"]:
        return "Pyrite hasn't made any Claude calls yet."
    lines = ["Claude calls Pyrite made:", _totals("Last 7 days", data["week"]), _totals("All time", data["all"])]
    lines += [_totals(kind["label"], kind) for kind in data["kinds"]]
    return "\n".join(lines)


GENERIC_VERDICTS = {"passed": "passed the assay", "blocked": "blocked by the assay", "changed": "changed since it was checked",
                    "unchecked": "not checked", "unwritten": "not written"}


def generic(found: dict[str, Any]) -> str:
    """`pyrite generic --list` for a person: what a generic resume can lean towards, by key, then the ones made."""
    lines = ["What a generic resume can lean towards (pyrite generic --lean KEY):"]
    if not found["leanings"]:
        lines.append("  Nothing yet: add sections of facts to profile/facts.md, or role types under Emphasis by track in "
                     "profile/run-notes.md.")
    for lean in found["leanings"]:
        where = {"facts": "facts.md", "ai-usage": "ai-usage/review.md"}.get(lean["source"], "run-notes.md")
        lines.append(f"  {plain(lean['key'])}  {plain(lean['label'])} ({where})")
    lines.append("Left out, the resume is balanced.")
    if found["made"]:
        lines.append("")
        lines.append("Made so far, newest first:")
        for item in found["made"]:
            lean = plain(item["label"]) if item["label"] else "no lean"
            lines.append(f"  {plain(item['folder'])}  {lean}, {GENERIC_VERDICTS.get(item['verdict'], item['verdict'])}")
            lines += [f"    Worth a look: {plain(warning)}" for warning in item["warnings"] if item["verdict"] == "passed"]
    return "\n".join(lines)


def sources(report: list[dict[str, Any]]) -> str:
    """One line a source, the failing ones first, with what to check under one that has never listed any, then how many
    answered."""
    from .discover import error_words  # Here, since this module has a discover() of its own.

    lines = []
    for row in sorted(report, key=lambda r: (r["ok"], r["source"])):
        state = f"{row['count']:>5} jobs" if row["ok"] else f"FAILED {plain(error_words(row['error']))}"
        lines.append(f"{plain(row['source']):<40} {plain(row['company']):<24} {state}")
        if row.get("hint"):
            lines.append(f"  {row['hint']}")
    lines.append(f"{sum(r['ok'] for r in report)}/{len(report)} sources responding")
    return "\n".join(lines)
