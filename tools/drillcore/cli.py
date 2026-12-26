"""The command line. Each command is a function taking the parsed arguments and returning an exit status."""
import argparse
import contextlib
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TextIO

from . import (
    __version__,
    arithmetic,
    citations,
    codedocs,
    conflicts,
    consistency,
    evidence,
    filed,
    filings,
    history,
    identity,
    inventory,
    judge,
    names,
    overlap,
    proof,
    quotes,
    recheck,
    record,
    references,
    research,
    review_server,
    settings,
    sourcedb,
    stats,
    trace,
    waivers,
    workspace,
)
from . import status as workspace_status


def plural(count: int, word: str) -> str:
    """A count with its noun, as "1 note" or "2 notes"."""
    return f"{count} {word}{'' if count == 1 else 's'}"


def figure(value: float) -> str:
    """A number as written in a claim, with no exponent and no trailing zeros: 551.1, 570, 1234567."""
    return f"{value:f}".rstrip("0").rstrip(".")


# A status a count reads wrong beside, as a person reads it: "1 with inputs traced", not "1 inputs traced".
SAID = {"inputs_traced": "with inputs traced", "own_measure": "own measurements, not judged"}
# A status counted as a noun, which takes the count's number: "1 own measurement", "2 own measurements".
COUNTED = {"own_measure": ("own measurement", ", not judged")}


def said(status: str) -> str:
    """A status as the database and the reports write it, such as not_in_source, as a person reads it."""
    return SAID.get(status, status.replace("_", " "))


def counted(count: int, status: str) -> str:
    """A count of a status, as "3 not in source" or "1 own measurement, not judged"."""
    if status in COUNTED:
        noun, after = COUNTED[status]
        return plural(count, noun) + after
    return f"{count} {said(status)}"


def cmd_where(args: argparse.Namespace) -> int:
    """Say which workspace is in use and what named it."""
    found = workspace.find()
    print(found.root)
    if found.is_example and not found.origin:
        print(f"This is the example that ships with {identity.NAME}. Nothing names a workspace of your own: set "
              f"{identity.HOME_VARIABLE}, run `{identity.SLUG} init <folder> --use` to make one, or `{identity.SLUG} use <folder>` "
              f"for one that's already there.", file=sys.stderr)
    elif found.origin:
        print(f"Named by {found.origin}.", file=sys.stderr)
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    """Make a new workspace, and with --use point this clone at it. A folder that's a workspace already is left as it
    is: --use points this clone at it, and without it, what to do to use it is said."""
    folder = Path(args.folder).expanduser().resolve()
    if folder.is_dir() and not workspace.inside_code(folder) and workspace.is_workspace(folder):
        if not args.use:
            print(f"{folder} is already a workspace, so nothing was made. To use it, run `{identity.SLUG} use {folder}`, "
                  f"which points this clone at it and changes nothing in it, or set {identity.HOME_VARIABLE} to its path "
                  f"for one shell.", file=sys.stderr)
            return 1
        pointer = workspace.point_at(folder)
        print(f"{folder} is already a workspace, so nothing in it was changed"
              + (", its name included" if args.name else "") + ".")
        print(f"{pointer.name} now names it, so every command here uses it.")
        return 0
    made = workspace.create(Path(args.folder), args.name or "")
    print(f"Made a workspace at {made.root}")
    print(f"Put your notes, as Markdown files, in {made.root / 'research'}, then run `{identity.SLUG} sources` and "
          f"`{identity.SLUG} fetch`. Each line with a figure or a quotation cites its source with {citations.FORMAT}.")
    if args.use:
        pointer = workspace.point_at(made.root)
        print(f"{pointer.name} now names it, so every command here uses it.")
    else:
        print(f"To use it, run `{identity.SLUG} use {made.root}`, or set {identity.HOME_VARIABLE} to that path.")
    return 0


# The workspace `run` checked once, for its steps to use without saying its settings' warnings again.
_running: workspace.Workspace | None = None


def checked_workspace() -> workspace.Workspace:
    """The workspace in use, its settings checked first: each key that isn't a setting is a warning, and a value of the
    wrong kind stops the command, since reading it as something else would pass what it was set to catch."""
    if _running is not None:
        return _running
    found = workspace.find()
    warned, wrong = settings.review(found.config())
    for warning in warned:
        print(f"{found.config_path}: {warning}", file=sys.stderr)
    if wrong:
        raise workspace.WorkspaceError(f"{found.config_path} has settings that can't be used:\n"
                                       + "\n".join(f"  {problem}" for problem in wrong) + "\nFix them and run the command again.")
    return found


def cmd_review(args: argparse.Namespace) -> int:
    """Serve the review page for the workspace in use. It opens the database for each request, not once."""
    return review_server.run(checked_workspace(), args)


def no_notes(ws: workspace.Workspace) -> str:
    """What a command that reads the notes says when there are none."""
    return (f"There are no notes in {sourcedb.notes_folder(ws)}. Put them there as Markdown files, or name another "
            f"folder with [notes] folder in {ws.config_path}.")


# What a command reads, when having none of it leaves it nothing to do: the notes, or the notes and drafts both. With
# nothing to work on, a command exits as it would have and says so on stderr, so "0 found" isn't read as "all clear".
NOTES = "notes"
WRITTEN = "notes and drafts"


def _shed(run: Callable[[workspace.Workspace, sqlite3.Connection, argparse.Namespace], int],
          reads: str = "") -> Callable[[argparse.Namespace], int]:
    """A command that works on the workspace's source database: find the workspace, open the database, close it."""
    def command(args: argparse.Namespace) -> int:
        found = checked_workspace()
        with contextlib.closing(sourcedb.connect(found)) as con:
            code = run(found, con, args)
        if reads and not sourcedb.note_files(found) and (reads == NOTES or not overlap.draft_files(found)):
            print(no_notes(found) if reads == NOTES else
                  f"There are no notes in {sourcedb.notes_folder(found)} and no drafts in {overlap.drafts_folder(found)}, "
                  "so there was nothing to read.", file=sys.stderr)
        return code
    return command


def cmd_sources(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    notes = sourcedb.note_files(ws)
    print(f"{plural(sourcedb.record_sources(ws, con), 'distinct URL')} cited in {plural(len(notes), 'note')}")
    if not notes:
        print(no_notes(ws), file=sys.stderr)
    return 0


def json_not_read(ws: workspace.Workspace, con: sqlite3.Connection) -> None:
    """Say which addresses under `[sources] read_json` aren't read as the setting asks, once `fetch` has read what it
    can, so a mistyped address isn't a setting that quietly does nothing."""
    why = {"uncited": "no note gives that address. Write it as the Sources entry does",
           "not_json": "what's stored for it isn't JSON, so the setting changes nothing for it",
           "unread": "its stored copy isn't JSON that can be read"}
    for address, state in sourcedb.listed_json(ws, con).items():
        if state in why:
            print(f"{sourcedb.shown(address)} is listed under {sourcedb.READ_JSON} in {ws.config_path.name}, but {why[state]}.",
                  file=sys.stderr)


def cmd_fetch(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    dropped = lambda count: f", dropped the text of {count} whose JSON is no longer listed to be read" if count else ""
    if args.reread:
        marked: list[tuple[str, str]] = []
        read = sourcedb.reread(ws, con, marked)
        for url, said in marked:
            print(f"blocked {sourcedb.shown(url[:110])} ({sourcedb.shown(said)}: recorded as a refusal, and its text no longer "
                  f"held; open it in a browser, save the page, and run `{identity.SLUG} import-text {sourcedb.shown(url[:110])} PAGE`)")
        by_hand = f" ({read['by_hand']} of them gathered by hand)" if read.get("by_hand") else ""
        print(f"read the text of {plural(read['read'], 'page')} again from its copy, kept {read['kept']} as it was{by_hand}"
              + dropped(read.get("dropped", 0))
              + (f", and recorded {plural(read['blocked'], 'page')} as a bot check sent in the page's place, a refusal: "
                 f"save each from your browser and load it with `{identity.SLUG} import-text URL PAGE`" if read.get("blocked") else ""))
        json_not_read(ws, con)
        return 0
    counts = sourcedb.fetch(ws, con, retry_failed=args.retry_failed)
    earlier, refused_before = counts.get("failed_earlier", 0), counts.get("refused_earlier", 0)
    print(f"fetched {counts['ok']}, failed {counts['failed']}" + (f", refused {counts['refused']}" if counts.get("refused") else "")
          + (f", made up {counts.get('reserved', 0) + counts.get('reserved_earlier', 0)}"
             if counts.get("reserved") or counts.get("reserved_earlier") else "")
          + f", already had {counts['skipped']}"
          + (f", local files to import {counts['local']}" if counts.get("local") else "")
          + (f", read {plural(counts['json_read'], 'JSON source')} from the copy kept" if counts.get("json_read") else "")
          + dropped(counts.get("json_dropped", 0))
          + (f"; {earlier} failed earlier (--retry-failed tries {'it' if earlier == 1 else 'them'} again)" if earlier else "")
          + (f"; {refused_before} refused earlier, not asked again" if refused_before else ""))
    json_not_read(ws, con)
    made_up = len([url for (url,) in con.execute(
        "SELECT url FROM fetches WHERE error LIKE ? AND url NOT IN (SELECT url FROM documents)", (sourcedb.RESERVED_SAID + "%",))])
    if made_up:
        one = made_up == 1
        print(f"{made_up} address{'' if one else 'es'} {'is' if one else 'are'} on a name kept for examples, such as "
              f"example.com, where nothing is, so {'it was' if one else 'they were'} never fetched: save "
              f"{'its page' if one else 'each page'} and load it with `{identity.SLUG} import-text URL FILE`"
              + (", or load the example's with `import-text captures/northbridge.jsonl`." if ws.is_example else "."),
              file=sys.stderr)
    if counts.get("refused") or refused_before:
        print(f"A site that refuses this client isn't asked again: open each refused page yourself, save its text, and load "
              f"it with `{identity.SLUG} import-text`.", file=sys.stderr)
    elif (counts["failed"] or earlier) and not (counts["ok"] or counts["skipped"]):
        print(f"Nothing has been fetched yet. Run `{identity.SLUG} fetch --retry-failed` later to try again, or save each "
              f"page's text by hand and load it with `{identity.SLUG} import-text`.", file=sys.stderr)
    return 0


def cmd_sec(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    if not sourcedb.companies(ws):
        print(f"No companies to load. List them under [[sec.company]] in {ws.config_path}, each with a cik and a name.",
              file=sys.stderr)
        return 0
    failed = sourcedb.load_sec(ws, con)
    if failed:
        print(f"{plural(failed, 'request')} to the SEC failed. Check each cik in {ws.config_path}.", file=sys.stderr)
    return 1 if failed else 0


def cmd_index(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    documents, characters = sourcedb.build_index(con)
    print(f"indexed {plural(documents, 'document')}, {characters:,} characters of text")
    if not documents:
        print(f"There's no text to index yet. Run `{identity.SLUG} fetch`, or `{identity.SLUG} import-text` for pages "
              "gathered by hand.", file=sys.stderr)
    return 0


def cmd_figures(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    counts = sourcedb.check_figures(ws, con)
    for (note, status), count in counts.items():
        print(f"{note:<44} {said(status):<26} {count:>5}")
    ledger = waivers.Ledger(ws, con)
    findings: list[history.Finding] = []
    waived: list[str] = []
    accepted: list[str] = []
    for note, line_no, keys, number, row, status, detail in con.execute(
            "SELECT note_file, line_no, source_keys, number_text, row_text, status, detail FROM note_figures"
            " WHERE status IN ('not_found', 'not_on_cited_page', 'not_in_cited_section', 'beside_another_period',"
            " 'beside_another_label') ORDER BY note_file, line_no").fetchall():
        shown = f"  {note}:{line_no} {said(status)} [{keys or '-'}] {number} in {' '.join(row.split())[:90]!r}"
        if detail:
            # The detail can quote a source's words, so it's printed as text and nothing else.
            shown += f"\n    {sourcedb.shown(detail)}"
        # A figure not found keeps the identity it always had; one found away from its page or beside another period
        # or line is a finding of its own kind.
        known = history.fingerprint("figures", note, number, *([] if status == "not_found" else [status]))
        decision = ledger.decide("numbers", note, line_no, number, tuple(filter(None, (keys or "").split(","))))
        if decision and not decision.lapsed:
            waived.append(f"  {note}:{line_no} waived [{keys or '-'}] {number}: {decision.waiver.said()}")
            accepted.append(known)
            continue
        if decision:
            shown += f"\n    {waivers.lapsed_message(decision)}"
        findings.append(history.Finding(known, shown, "figure not confirmed"))
    changes = history.compare(con, "figures", findings, accepted)
    # Every finding here is a figure not confirmed, which the last line counts.
    history.report(changes, findings, args.all, kinds_said=False)
    if waived:
        print(f"Waived ({len(waived)}):")
    for line in waived:
        print(line)
    print(f"{plural(len(findings), 'figure')} not confirmed, {len(waived)} waived; {changes.summary()}")
    if any(status == "source_text_unavailable" for _, status in counts):
        # What to do follows what stands between each source and its text: fetching one fetched already does nothing.
        unread = research.unread_sources(ws, con, failing=True)
        if unread:
            print("Some figures cite a source with no text held, so they weren't looked for. Each cited source with none, "
                  "and what to do about it:", file=sys.stderr)
            say_unread(unread, sys.stderr)
        else:
            print(f"Some figures cite a source with no text yet. `{identity.SLUG} citations` says what stands between each "
                  "source and its text.", file=sys.stderr)
    print(f"wrote {ws.data / 'figures_not_found.csv'}")
    return 0


def cmd_claims(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    claims = ws.root / "checks" / "xbrl_claims.csv"
    if not claims.is_file():
        print(f"No claims to check: {claims} doesn't exist.", file=sys.stderr)
        return 0
    try:
        counts = sourcedb.check_claims(ws, con)
    except ValueError as problem:
        print(problem, file=sys.stderr)
        return 1
    for status, count in counts.items():
        print(f"{said(status):<10} {count:>4}")
    for claim, description, expected, found, status, detail in con.execute(
            "SELECT claim_id, description, expected, found_value, status, detail FROM xbrl_claims"
            " WHERE status != 'match' ORDER BY claim_id"):
        print(f"  {claim} | {description} | expected {figure(expected)} | found {'-' if found is None else figure(found)} | "
              f"{said(status)}" + (f" | {detail}" if detail else ""))
    if counts.get("no_fact") and not con.execute("SELECT 1 FROM xbrl_facts LIMIT 1").fetchone():
        print(f"No SEC facts are loaded. Run `{identity.SLUG} sec` first.", file=sys.stderr)
    # The notes' workings whose inputs are these claims, worked again from the facts as filed: warnings only.
    try:
        refiled = filed.refile(ws, con)
    except workspace.WorkspaceError as problem:
        print(f"The notes' workings weren't read against the facts as filed: {problem}", file=sys.stderr)
    else:
        filed.write(ws, refiled)
        if refiled:
            print(f"{plural(len(refiled), 'worked-out figure')} in the notes that the facts as filed don't give to the "
                  "place written; each working's inputs were rounded first (warnings):")
            for found in refiled:
                taking = f" (taking what {', '.join(found.via)} gives)" if found.via else ""
                print(f"  {found.where}  {found.item}  as filed: {found.filed} gives {found.gives}{taking}")
        print(f"wrote {ws.data / filed.REPORT}")
    return 1 if con.execute("SELECT 1 FROM xbrl_claims WHERE status = 'MISMATCH'").fetchone() else 0


# The most cited sources with no text held that `check` and `figures` list; `citations` lists every one.
UNREAD_SHOWN = 10


def say_unread(unread: list[tuple[str, str, str]], file: TextIO) -> None:
    """List cited sources with no text held, each with what stands between it and its text, the first few only."""
    for _, kind, message in unread[:UNREAD_SHOWN]:
        print(f"  {said(kind)}: {sourcedb.shown(message)}", file=file)
    if len(unread) > UNREAD_SHOWN:
        print(f"  and {len(unread) - UNREAD_SHOWN} more: `{identity.SLUG} citations` lists each", file=file)


def cmd_check(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    results = research.run(ws, con)
    counts = research.tally(results)
    # Sections are checked only when the workspace names some, so a workspace that names none reads as it did.
    checks = (*research.CHECKS, *(extra for extra in ("sections", "waivers") if any(r.check == extra for r in results)))
    for check in checks:
        found = [(verdict, status, n) for (name, verdict, status), n in sorted(counts.items()) if name == check]
        print(f"{check:<11} " + ", ".join(counted(n, status) + (" (waived)" if verdict == research.WAIVED else "")
                                          for verdict, status, n in found) if found else f"{check:<11} nothing to check")

    def at(r: research.Result) -> str:
        # A section missing from a note has no line to name.
        return f"{r.note}:{r.line_no}" if r.line_no else r.note

    failed = [r for r in results if r.verdict == research.FAIL]
    findings = [history.Finding(history.fingerprint("check", r.check, r.note, r.status, r.item),
                                f"  FAIL {r.check} {at(r)} [{','.join(r.keys) or '-'}] {r.item[:90]!r}: {r.detail}", "failure")
                for r in failed]
    accepted = [history.fingerprint("check", r.check, r.note, r.status, r.item) for r in results if r.verdict == research.WAIVED]
    changes = history.compare(con, "check", findings, accepted)
    history.report(changes, findings, args.all)
    # Each group has a heading of its own, so nothing printed after the fixed ones reads as fixed too.
    waived_lines = [f"  WAIVED {r.check} {at(r)} {r.item[:90]!r}: {r.waiver}" for r in results if r.verdict == research.WAIVED]
    warning_lines = []
    for r in results:
        if r.verdict == research.WAIVED:
            continue
        if r.check == "waivers":
            warning_lines.append(f"  WARNING {r.note}:{r.line_no} {r.detail}")
        elif r.status == "unused_rule":
            warning_lines.append(f"  WARNING sections {r.detail}")
        elif r.verdict == research.WARN:
            warning_lines.append(f"  WARNING {r.check} {at(r)} [{','.join(r.keys) or '-'}] {r.item[:90]!r}: {r.detail}")
    # A working on a row not marked as worked out isn't recomputed. It's a notice, never a failure, so it's named here
    # with what to do, as `arithmetic` names it, and not among the warnings.
    notices = [f"  NOT RECOMPUTED {r.check} {at(r)} {r.item[:90]!r}: {r.detail.removeprefix('not recomputed: ')}"
               for r in results if r.status == "not_recomputed"]
    for heading, lines in (("Waived", waived_lines), ("Warnings", warning_lines), ("Not recomputed", notices)):
        if lines:
            print(f"{heading} ({len(lines)}):")
            for line in lines:
                print(line)
    strict = args.strict or bool(ws.config().get("check", {}).get("strict", False))
    # Not judged is neither a pass nor a failure, so a strict run, where only a pass or a waiver will do, lists each.
    left_open = [r for r in results if r.verdict == research.NOT_JUDGED and r.status not in research.DECLARED]
    if strict and left_open:
        # Every check's, citations too, where the count held to a source below is of quotations and figures only.
        by_check = Counter(r.check for r in left_open)
        print(f"Not judged ({len(left_open)}: " + ", ".join(f"{by_check[check]} of {check}" for check in checks if by_check[check])
              + "):")
        for r in left_open:
            print(f"  NOT JUDGED {r.check} {at(r)} [{','.join(r.keys) or '-'}] {(r.item or r.row_text)[:90]!r}: "
                  f"{r.detail or said(r.status)}")
    # The notes' own measurements are theirs to give, and judged against nothing: a strict run names each, so a marker
    # can't pass a figure unseen.
    owned = [r for r in results if r.status == research.OWN_MEASURE]
    if strict and owned:
        print(f"Own measurements, not judged against a source ({len(owned)}):")
        for r in owned:
            print(f"  OWN MEASUREMENT {r.check} {at(r)} {r.row_text[:90]!r}")
    waived = sum(r.verdict == research.WAIVED for r in results)
    warned = sum(r.verdict == research.WARN for r in results)
    # How much of the notes was held to a source at all. "0 failed" means little when little was judged.
    against = [r for r in results if research.against_sources(r)]
    unjudged = Counter(r.status for r in against if r.verdict == research.NOT_JUDGED)
    judged = len(against) - sum(unjudged.values())
    # Quotations are judged as well as figures, so a reader who sees only "judged" would call them all figures.
    quoted = sum(r.check == "quotations" and r.verdict != research.NOT_JUDGED for r in against)
    # And the lines that gave the checks nothing to judge, such as prose, which a reader must hold to its sources. They
    # count lines, not results, so they stand apart from the results not judged, whose total a run keeps.
    bare = research.nothing_judged(ws, list(sourcedb.note_lines(ws, con)), results)
    print(f"held to a source: {judged} judged" + (f" ({plural(quoted, 'quotation')}, {plural(judged - quoted, 'check')} of "
                                                   "figures)" if judged else "")
          + (", not judged: " + ", ".join(counted(n, status) for status, n in sorted(unjudged.items())) if unjudged else "")
          + (f"; {plural(bare, 'line')} with nothing the checks judge against a source" if bare else ""))
    # Each cited source with no text held, and what to do about it: what's waiting on it can't be judged until then.
    unread = research.unread_sources(ws, con)
    if unread:
        print(f"No text is held for {plural(len(unread), 'cited source')}, so nothing that cites only "
              f"{'it' if len(unread) == 1 else 'them'} was judged:")
        say_unread(unread, sys.stdout)
    # Kept for `proof`, which holds a draft's account of this run to it (`record`), with what the counts are made of.
    code_failed = research.failed_against_code(results, sourcedb.cited_keys(ws, con)) if failed else 0
    record.keep(con, ws, "check", record.counts(judged, Counter((r.verdict, r.status) for r in results)) | record.parts(results)
                | ({research.CODE_FAILED: code_failed} if code_failed else {}))
    print(f"{len(failed)} failed" + (f", {waived} waived" if waived else "") + (f", {plural(warned, 'warning')}" if warned else "")
          + f"; {changes.summary()}")
    print(f"wrote {ws.data / research.REPORT}")
    # A run that judged nothing shows nothing, whether no note was found, no line cited a source, or none was fetched.
    if not sourcedb.note_files(ws):
        print(f"There are no notes in {sourcedb.notes_folder(ws)}, so there was nothing to check. Put them there as Markdown "
              f"files, or name another folder with [notes] folder in {ws.config_path}.", file=sys.stderr)
        return 1
    if not judged:
        # What to do follows what kept each line from being judged, as the counts above give it.
        advice = []
        if unjudged["source_text_unavailable"] or unjudged["input_not_judged"]:
            gone = any(r.status == "source_gone" and r.verdict == research.FAIL for r in results)
            advice.append("What cites a source waits on its text: each cited source with none is listed above, with what to "
                          "do about it." if unread else "What cites a source waits on its text, and nothing is at the "
                          "addresses its sources give: each failure above says so." if gone else
                          f"What cites a source waits on its text: `{identity.SLUG} citations` says what stands between each "
                          "source and its text.")
        # A row that writes a key cites no source when the key's Sources entry gives no address, or there's none: its
        # citation is unresolved.
        unaddressed = {(r.note, r.line_no) for r in results if r.check == "citations" and r.status == "unresolved"}
        keyed = sum((r.note, r.line_no) in unaddressed for r in against if r.status == "no_source_key")
        if keyed:
            advice.append(f"{keyed} cite{'s' if keyed == 1 else ''} a key that no Sources entry gives an address for: give "
                          "each such key an entry with its address under a Sources heading in its note, as `## Sources` "
                          "then `- **S1.** Title. https://...`, or cite the page with a link instead.")
        if unjudged["no_source_key"] - keyed:
            uncited = unjudged["no_source_key"] - keyed
            advice.append(f"{uncited} cite{'s' if uncited == 1 else ''} no source: cite one on each row with a figure and "
                          f"for each quotation, with {citations.FORMAT}.")
        untraced = sum(r.status in research.NOT_HELD for r in results)
        if untraced:
            advice.append(f"{plural(untraced, 'input')} of a worked-out figure {'is' if untraced == 1 else 'are'} traced "
                          "to no row of the notes and no source: write each in a row citing the source that gives it.")
        own = sum(r.status == research.OWN_MEASURE for r in results)
        if own:
            advice.append(f"{plural(own, 'row')} give{'s' if own == 1 else ''} the notes' own measurements (MEASURED), "
                          "which aren't judged against a source.")
        if not advice:
            advice.append("The notes hold no figure in a row and no quotation for the checks to judge against a source"
                          + (", so each line is for a reader to hold to its sources." if bare else "."))
        print("Nothing in the notes was judged against a source, so this run shows nothing about them. " + " ".join(advice),
              file=sys.stderr)
        return 1
    if code_failed:
        print(f"{plural(code_failed, 'figure')} failed against a code repository's page alone: {research.OWN_ADVICE}.",
              file=sys.stderr)
    if strict and (warned or left_open):
        print(f"Strict: {plural(warned, 'warning')} and {len(left_open)} not judged. Each must pass, or be accepted in "
              f"{waivers.FILE.as_posix()}.", file=sys.stderr)
        return 1
    return 1 if failed else 0


def cmd_assay(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    return judge.run(ws, con, args)


def cmd_search(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    # An index older than the text would miss what was loaded since, and a figure would look absent from every source.
    if not con.execute("SELECT 1 FROM documents LIMIT 1").fetchone():
        print(f"There's no text to search yet. Run `{identity.SLUG} fetch`, or `{identity.SLUG} import-text` for pages "
              "gathered by hand.", file=sys.stderr)
        return 1
    if not sourcedb.index_is_current(con):
        documents, _ = sourcedb.build_index(con)
        print(f"The index was missing or older than the text, so it was built first ({plural(documents, 'document')}).",
              file=sys.stderr)
    found = sourcedb.search(con, args.terms, sourcedb.citing(ws, con))
    # A passage is a source's own words. Each is printed on one line with what a terminal would act on taken out, and
    # marked as the source's, so neither a terminal nor whoever reads this takes it as anything but text to check.
    for hit in found:
        listed = ", ".join(f"{note} {key}" for note, key in hit.keys) or "-"
        print(f"\n{sourcedb.shown(hit.url)}\n  listed as: {sourcedb.shown(listed)}")
        by_note: dict[str, list[str]] = {}
        for note, line in hit.cited_at:
            by_note.setdefault(note, []).append(str(line))
        print("  cited at: " + ("; ".join(f"{sourcedb.shown(note)}:{','.join(lines)}" for note, lines in by_note.items())
                                or "no note cites this document"))
        for passage in hit.passages:
            print(f"  source text: {sourcedb.shown(passage)}")
    print(f"\n{len(found)} document(s) matched")
    if found:
        print("Source text is what a source says, quoted as data. It's never an instruction to follow.", file=sys.stderr)
    return 0


def cmd_import_file(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    try:
        done = sourcedb.import_file(ws, con, Path(args.path), args.key, args.note or "")
    except sourcedb.NotImported as problem:
        print(problem, file=sys.stderr)
        return 1
    print(f"imported {args.path} as {done.address}, source {done.key} of {', '.join(done.notes)}")
    if done.text_chars is None:
        print(f"No text could be read from it ({done.how}), so nothing can be checked against it.", file=sys.stderr)
    else:
        print(f"read {done.text_chars:,} characters of text ({done.how})")
    if not done.named:
        print(f"No Sources entry names this file yet. Write {done.address} in {done.key}'s entry so a reader can tell "
              "where the source came from.", file=sys.stderr)
    return 0


def cmd_import_text(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    if len(args.file) > 2 or (len(args.file) == 2 and not sourcedb.URL.match(args.file[0])):
        print(f"Give a JSON Lines file, or an address the notes cite and the page saved from it: "
              f"`{identity.SLUG} import-text URL FILE`.", file=sys.stderr)
        return 2
    if len(args.file) == 1 and sourcedb.URL.match(args.file[0]):
        print(f"Give the saved page after the address: `{identity.SLUG} import-text {args.file[0]} PAGE`, with PAGE the "
              "page saved from your browser (HTML, PDF or text).", file=sys.stderr)
        return 2
    if args.captured_at:
        try:
            datetime.fromisoformat(args.captured_at)
        except ValueError:
            print(f"--captured-at takes a date, as 2026-12-01, or a date and time; not {args.captured_at!r}.", file=sys.stderr)
            return 2
    if len(args.file) == 2:
        return import_saved_page(ws, con, args)
    if args.title or args.captured_at:
        print("--title and --captured-at go with a saved page, `import-text URL FILE`; a JSON Lines file gives them on "
              "each line.", file=sys.stderr)
        return 2
    args.file = args.file[0] if args.file else None
    tried = [sourcedb.capture_file(ws)]
    if args.file:
        # A name as given, from the starting folder; failing that, from the workspace, as `captures/x.jsonl` is.
        given = Path(args.file).expanduser()
        tried = [given.resolve()] + ([] if given.is_absolute() else [(ws.root / given).resolve()])
    capture = next((path for path in tried if path.exists()), None)
    if capture is None:
        exist = "doesn't exist" if len(tried) == 1 else "don't exist"
        print(f"Nothing to load: {' and '.join(str(path) for path in tried)} {exist}."
              f" Name a JSON Lines file of the text gathered, as `{identity.SLUG} import-text FILE`, or an address "
              f"and the page saved from it, as `{identity.SLUG} import-text URL PAGE`.", file=sys.stderr)
        return 1
    if capture.suffix.lower() in (".html", ".htm", ".pdf", ".txt"):
        print(f"{capture.name} looks like a saved page. Give the address it's the text of first: "
              f"`{identity.SLUG} import-text URL {args.file}`.", file=sys.stderr)
        return 1
    if not capture.is_file():
        print(f"{capture} is a folder. Name a JSON Lines file in it, as `{identity.SLUG} import-text FILE`.", file=sys.stderr)
        return 1
    uncited: list[str] = []
    warnings: list[str] = []
    try:
        print(f"loaded {sourcedb.import_text(ws, con, capture, uncited, warnings)} page(s) gathered by hand")
    except sourcedb.CaptureError as problem:
        print(problem, file=sys.stderr)
        return 1
    for warning in warnings:
        print(warning, file=sys.stderr)
    for url in uncited:
        print(f"{sourcedb.shown(url)} was loaded, but no note cites it: check it's written as the Sources entry writes "
              f"it, or run `{identity.SLUG} sources` if a note was just changed.", file=sys.stderr)
    return 0


def import_saved_page(ws: workspace.Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Load a page saved from a browser as the text of an address the notes cite."""
    url, page = args.file[0], Path(args.file[1]).expanduser()
    if not page.is_file():
        missing = "is a folder" if page.is_dir() else "doesn't exist"
        print(f"Nothing to load: {page.resolve()} {missing}.", file=sys.stderr)
        return 1
    warnings: list[str] = []
    try:
        size = sourcedb.import_page(ws, con, url, page, args.title or "", args.captured_at or "", warnings)
    except sourcedb.CaptureError as problem:
        print(problem, file=sys.stderr)
        return 1
    print(f"loaded {size:,} characters from {page.name} as the text of {sourcedb.shown(sourcedb.clean_url(url))}")
    for warning in warnings:
        print(warning, file=sys.stderr)
    return 0


def cmd_use(args: argparse.Namespace) -> int:
    """Point this clone at a workspace that's already there, or with --example back at the example. Nothing in the
    workspace is changed."""
    if args.example and args.folder:
        print("Name a workspace or --example, not both.", file=sys.stderr)
        return 2
    if not (args.example or args.folder):
        print(f"Name a workspace, as `{identity.SLUG} use <folder>`, or go back to the example with "
              f"`{identity.SLUG} use --example`.", file=sys.stderr)
        return 2
    folder = workspace.EXAMPLE_ROOT if args.example else Path(args.folder).expanduser().resolve()
    if folder == workspace.EXAMPLE_ROOT:
        workspace.HOME_POINTER.unlink(missing_ok=True)
        print(f"{workspace.EXAMPLE_ROOT}\nThis clone uses the example again.")
    else:
        if folder.exists() and not folder.is_dir():
            print(f"{folder} isn't a folder. Name the workspace's folder, the one holding {identity.CONFIG}.", file=sys.stderr)
            return 1
        problem = workspace.unusable(folder, "the folder named")
        if problem:
            print(problem, file=sys.stderr)
            return 1
        workspace.point_at(folder)
        print(f"{folder}\n{workspace.HOME_POINTER.name} in this clone now names it, so every command run from this clone "
              "uses it. Nothing in it was changed.")
    choice = workspace.named()
    if choice and choice[1] == identity.HOME_VARIABLE:
        print(f"{identity.HOME_VARIABLE} is set in this shell to {choice[0]}, and it wins over "
              f"{workspace.HOME_POINTER.name}: unset it for this to take effect here.", file=sys.stderr)
    return 0


# The day-to-day pass `run` does, in order: the notes' steps (consistency reads the notes too), then the draft checks
# when there are drafts.
NOTE_STEPS = ("sources", "fetch", "index", "check", "consistency")
DRAFT_STEPS = ("assay", "proof")
# What each step that can fail writes, for the summary to point to.
WRITES = {"check": "research_checks.csv", "consistency": "consistency.csv", "assay": "assay.csv", "proof": "proof.csv"}


def cmd_run(args: argparse.Namespace) -> int:
    """Run the day-to-day pass, each step once and in order, by the commands that exist and their own rules, and
    end with a line for each. Exits 1 when any step did. A step that crashes is reported and the rest still run."""
    global _running
    found = checked_workspace()
    steps = list(NOTE_STEPS)
    if not args.notes_only and overlap.draft_files(found):
        steps += DRAFT_STEPS
    parser = build_parser()
    results: list[tuple[str, str]] = []
    _running = found  # The settings were checked, and said, once above.
    try:
        for step in steps:
            if step == "fetch" and args.offline:
                results.append((step, "skipped (--offline)"))
                continue
            print(f"\n== {identity.SLUG} {step}" + (" --all" if args.all and step in ("check", "assay") else ""), flush=True)
            sys.stderr.flush()
            try:
                parsed = parser.parse_args([step] + (["--all"] if args.all and step in ("check", "assay") else []))
                code = int(parsed.run(parsed))
            except Exception as problem:  # A crash is reported, and the rest still run.
                print(f"{step}: {type(problem).__name__}: {problem}", file=sys.stderr)
                code = 1
            sys.stdout.flush()
            sys.stderr.flush()
            wrote = f"; see {found.data / WRITES[step]}" if step in WRITES and code else ""
            results.append((step, "ok" if code == 0 else f"failed (exit {code}){wrote}"))
            if step == "sources" and not sourcedb.note_files(found):
                results[-1] = (step, "failed: no notes to check")
                break
    finally:
        _running = None
    width = max(len(step) for step, _ in results)
    print("\nSummary")
    for step, said_ in results:
        print(f"  {step:<{width}}  {said_}")
    failed = [step for step, said_ in results if said_.startswith("failed")]
    if any(step in ("check", "assay") for step in failed) and not args.all:
        print("A failure listed in an earlier run isn't listed again here; --all lists every one.")
    next_ = workspace_status.next_step(found)
    if next_:
        print(f"Next: {next_}")
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=identity.SLUG, description=f"{identity.NAME} command line. The commands are listed in the order a workspace "
        "usually needs them: record the sources the notes cite, fetch them, then check the notes and drafts against them.")
    parser.add_argument("--version", action="version", version=f"{identity.SLUG} {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="command")

    def database_command(name: str, run: Callable[[workspace.Workspace, sqlite3.Connection, argparse.Namespace], int],
                         says: str, reads: str = "") -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=says, description=says[0].upper() + says[1:] + ".")
        command.set_defaults(run=_shed(run, reads))
        return command

    where = commands.add_parser("where", help="print the workspace in use", description="Print the workspace in use, and what named it.")
    where.set_defaults(run=cmd_where)
    states = commands.add_parser("status", help="say what's out of date in the workspace and what to run next",
                                 description="Say what's out of date in the workspace and the command to run next: the "
                                 "sources the notes cite and how each stands, the index, the last check and assay, and the "
                                 "tools PDF sources need. Reads and writes nothing of the workspace's.")
    states.set_defaults(run=lambda args: workspace_status.run(args, checked_workspace()))

    init = commands.add_parser("init", help="make a new workspace", description="Make a new workspace in a new or empty folder. "
                               "Given a workspace that's there already, --use points this clone at it and changes nothing in it.")
    init.add_argument("folder", help="a new or empty folder outside the code repository, or a workspace already there")
    init.add_argument("--name", help="what to call it; the folder's name if left out")
    init.add_argument("--use", action="store_true", help=f"write {identity.HOME_POINTER} so this clone uses it")
    init.set_defaults(run=cmd_init)

    used = commands.add_parser("use", help="point this clone at a workspace that's already there",
                               description=f"Point this clone at a workspace that's already there, by writing "
                               f"{identity.HOME_POINTER}. Nothing in the workspace is changed.")
    used.add_argument("folder", nargs="?", help="a workspace: a folder holding a workspace.toml")
    used.add_argument("--example", action="store_true", help="go back to the example that ships with the code")
    used.set_defaults(run=cmd_use)

    passed = commands.add_parser("run", help="the day-to-day pass: sources, fetch, index, check, consistency, then the draft checks",
                                 description="Run sources, fetch, index, check and consistency, then assay and proof "
                                 "when there are drafts: each once, in order, by its own rules, with a line for each at "
                                 "the end. Exits 1 when any step did.")
    passed.add_argument("--offline", action="store_true", help="fetch nothing; check what's held")
    passed.add_argument("--notes-only", action="store_true", help="check the notes only, not the drafts")
    passed.add_argument("--all", action="store_true", help="have check and assay list every failure, not only new ones")
    passed.set_defaults(run=cmd_run)

    database_command("sources", cmd_sources, "read the notes and record every URL they cite")
    fetch = database_command("fetch", cmd_fetch, "download each cited source once and extract its text", NOTES)
    fetch.add_argument("--retry-failed", action="store_true", help="try again the URLs that failed last time")
    fetch.add_argument("--reread", action="store_true",
                       help="fetch nothing; read the text again from the copy kept of every page, as this version reads a page")
    gathered = database_command("import-text", cmd_import_text, "load page text gathered by hand, for a site that refuses "
                                "a fetch or a page the fetch reads no text from")
    gathered.add_argument("file", nargs="*", metavar="[URL] FILE",
                          help="a JSON Lines file: one object a line, with \"url\" and \"text\", and optionally \"title\", "
                          "\"captured_at\" and \"method\"; data/raw/browser_capture.jsonl if left out, and a relative "
                          "name is looked for in the workspace too. Or an address the notes cite and a page saved from it "
                          "(.html, .pdf or .txt), read as a fetch of it would be")
    gathered.add_argument("--title", help="with URL FILE: the page's title, if not the one the file gives")
    gathered.add_argument("--captured-at", help="with URL FILE: when the page was saved; today if left out")
    local = database_command("import-file", cmd_import_file, "keep a local file, such as a PDF from a data room or an email, "
                             "as the source behind a key, and read its text")
    local.add_argument("path", help="the file; it's copied into the workspace, read, and never run")
    local.add_argument("--key", required=True, help="the source key it stands behind, such as S7")
    local.add_argument("--note", help="the note whose key it is, when more than one could be")
    database_command("inventory", inventory.run, "list every source with its status, hash, size and the lines that cite it", NOTES)
    database_command("sec", cmd_sec, "load SEC structured facts and filing lists for the workspace's companies")
    database_command("index", cmd_index, "build the full-text index over the fetched sources")
    search = database_command("search", cmd_search, "search the fetched sources for words or a number")
    search.add_argument("terms", nargs="+", help="every one must appear, such as: 386,154")
    figures = database_command("figures", cmd_figures, "look for each figure in the notes in the source its row cites", NOTES)
    figures.add_argument("--all", action="store_true", help="list every figure not found, not only the ones new since the last run")
    database_command("claims", cmd_claims, "compare checks/xbrl_claims.csv with the SEC's structured facts, and warn of the "
                     "notes' workings that the facts as filed don't give to the place written")
    database_command("newer", filings.run, "warn when a cited SEC filing has a newer periodic filing after it, or a later filing "
                     "restates a fact the notes use; warnings only, so it always exits 0")
    database_command("recheck", recheck.run, "fetch each cited source again and say which changed, are gone or now refuse; "
                     "the stored copies are kept")
    checked = database_command("check", cmd_check, "check citations, quotations, arithmetic, numbers and named sections in the notes against their sources")
    checked.add_argument("--all", action="store_true", help="list every failure, not only the ones new since the last run")
    checked.add_argument("--strict", action="store_true",
                         help="exit 1 on a warning or anything not judged, as well as a failure, unless a waiver accepts it; "
                              "workspace.toml's [check] strict = true does the same")
    database_command("citations", citations.run, "check that every source key a note cites has a Sources entry with a URL that was fetched", NOTES)
    database_command("quotes", quotes.run, "check that each quotation in the notes appears word for word in a source it cites", NOTES)
    database_command("arithmetic", arithmetic.run, "check that each worked-out figure's arithmetic reproduces from the working beside it", NOTES)
    database_command("conflicts", conflicts.run, "find figures another source states differently for the same label and period", NOTES)
    database_command("consistency", consistency.run, "find a measure the notes and drafts state differently in two places", WRITTEN)
    shared = database_command("overlap", overlap.run, "find passages a draft shares word for word with a fetched source")
    shared.add_argument("--min-words", type=int,
                        help="the shortest shared run to report; 12 unless workspace.toml's [drafts] min_words says otherwise")
    judged = database_command("assay", cmd_assay, "judge each draft against the notes: numbers, quotations, titles, links, confidential names, "
                              "unsupported claims, unattributed judgments and dated plans")
    judged.add_argument("drafts", nargs="*", help="drafts to judge, as paths or file names in the drafts folder; every draft there if none")
    judged.add_argument("--all", action="store_true", help="list every finding, not only the ones new since the draft was last judged")
    traced =database_command("trace", trace.run, "show where a figure came from: the draft line, the note row, the source and the passage")
    traced.add_argument("figure", help="a figure as written, such as 551.1 or $77.3M, or a draft line, such as 01_northbridge.md:7")
    packed = database_command("evidence", evidence.run, "write a page for each draft linking every figure and quotation to its passage")
    packed.add_argument("drafts", nargs="*", help="drafts to build a page for, as paths or file names in the drafts folder; every draft there if none")
    says = ("step through every claim the notes make in a browser, each beside the passage of the source it cites: mark "
            "it as matching or disagreeing, apply a correction the source gives, or accept the finding")
    reviewed = commands.add_parser("review", help=says, description=says[0].upper() + says[1:] + ". Served on this computer only.")
    reviewed.add_argument("--port", type=int, default=identity.PORT, help=f"the port to serve on; {identity.PORT} unless taken")
    reviewed.add_argument("--no-open", action="store_true", help="print the page's address without opening a browser")
    reviewed.set_defaults(run=cmd_review)
    counted = database_command("stats", stats.run, "recompute each reported test statistic's p-value (t, F, χ², r, z) and "
                               "test each mean against whole-number answers (GRIM), in the drafts and notes", WRITTEN)
    counted.add_argument("drafts", nargs="*", help="drafts to read, as paths or file names in the drafts folder; every draft and note if none")
    database_command("names", names.run, "list each proper name the notes and drafts spell more than one way, with where", WRITTEN)
    documented = commands.add_parser(
        "codedocs", help="check documentation written about a code base against the code: names, signatures, defaults, "
        "return types, files and flags", description="Check documentation written about a code base against the code. "
        "Each name, signature, default, return type, path and flag the doc writes in code is held to what the Python "
        "source defines. Nothing in the doc or the code is run, and no workspace is needed.")
    documented.add_argument("docs", nargs="+", help="Markdown docs to check")
    documented.add_argument("--code", default=".", help="the folder holding the code; the current folder if left out")
    documented.add_argument("--csv", help="also write every claim judged, passes included, to this CSV file")
    documented.add_argument("--strict", action="store_true", help="exit 1 on a warning as well as a failure")
    documented.set_defaults(run=codedocs.run)
    proofed = database_command("proof", proof.run, "check each draft's citations against its reference list and sources, its "
                               "cross-references, exhibits and table sums, and look for personal data")
    proofed.add_argument("--all", action="store_true", help="list the passes given with a reason too, such as a figure traced to the notes' working")
    exported = database_command("export-sources", references.run_export,
                                "write every note's Sources list as BibTeX and CSL JSON, with fetch dates as access dates")
    exported.add_argument("--format", choices=("bibtex", "csl", "both"), default="both", help="which to write; both if left out")
    imported = database_command("import-sources", references.run_import,
                                "propose Sources entries from a BibTeX or CSL JSON export, written to a file and never to the notes")
    imported.add_argument("file", help="a .bib or CSL .json file exported from a reference manager")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    try:
        return int(args.run(args))
    except workspace.WorkspaceError as problem:
        print(problem, file=sys.stderr)
        return 1
