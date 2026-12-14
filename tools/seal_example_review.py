#!/usr/bin/env python3
"""Seal the fictional candidate's AI usage review in example/profile/ai-usage, so the demo shows one that counts.

There are no real records behind the example, so its evidence.md and review.md are written by hand, for the fictional
candidate alone. This checks every line of the review against that evidence with the very check a review run uses
(aiusage_review.line_errors), refuses if any line fails, writes review.md as a run would, and seals both files in
seal.json as `pyrite ai-usage gather` and a run do. Nothing is gathered and no model is involved.

Run it after changing either file, the example's [guard] rules or its "Do not use" names, or after the checker's
version changes. Until then the example's review is out of date, and test_ai_usage fails saying to run this:

    .venv/Scripts/python.exe tools/seal_example_review.py      (.venv/bin/python elsewhere)
"""
import os
import re
import sys
from datetime import date
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / "tools"))
os.environ["PYRITE_HOME"] = str(CODE / "example")  # Before Pyrite loads, so it reads only the example.

from assay import seal  # noqa: E402
from pyrite import aiusage, aiusage_review, checks, store  # noqa: E402

WRITTEN = re.compile(r"Written by Claude on (\d{4}-\d{2}-\d{2})")
GATHERED = re.compile(r"Gathered on (\d{4}-\d{2}-\d{2})")


def main() -> int:
    if not store.IS_EXAMPLE:
        sys.exit("This seals only the example's review, and Pyrite isn't reading the example.")
    folder = store.EXAMPLE_ROOT / aiusage.FOLDER
    cfg = store.load_config()
    evidence = (folder / aiusage.EVIDENCE).read_bytes()
    text = evidence.decode("utf-8")
    review = (folder / aiusage.REVIEW).read_text(encoding="utf-8")
    items = [(line["section"], line["text"]) for line in aiusage.parse_review(review)]
    empty = [name for name in aiusage.SECTIONS if not any(section == name for section, _ in items)]
    if empty:
        sys.exit(f"The example's review has nothing under {', '.join(empty)}.")
    failed = [(section, line, errors) for section, line in items
              if (errors := aiusage_review.line_errors(section, line, cfg, text))]
    for section, line, errors in failed:
        print(f"({section}) {line}\n" + "\n".join(f"  - {error}" for error in errors), file=sys.stderr)
    if failed:
        sys.exit("Those lines don't pass against the example's evidence, so nothing was sealed.")
    found_gathered, found_written = GATHERED.search(text), WRITTEN.search(review)
    gathered = found_gathered[1] if found_gathered else date.today().isoformat()
    written = found_written[1] if found_written else gathered
    data = aiusage.review_markdown(items, 0, date.fromisoformat(written)).encode("utf-8")
    (folder / aiusage.REVIEW).write_bytes(data)
    found = aiusage.read_seal(store.EXAMPLE_ROOT)
    found["evidence"] = {aiusage.EVIDENCE: seal.digest(evidence), "gathered": f"{gathered}T09:00:00+00:00",
                         "figures": aiusage.figure_count(text)}
    found["review"] = {aiusage.REVIEW: seal.digest(data), aiusage.EVIDENCE: seal.digest(evidence),
                       "rules": aiusage.rules_digest(cfg, store.EXAMPLE_ROOT), "checker": checks.CHECKER_VERSION,
                       "written": f"{written}T09:30:00+00:00", "dropped": 0}
    aiusage._write_seal(found)
    status = aiusage.state(cfg, store.EXAMPLE_ROOT)["status"]
    print(f"Sealed the example's review: {len(items)} lines, against {found['evidence']['figures']} figures. It's {status}.")
    return 0 if status == "sealed" else 1


if __name__ == "__main__":
    sys.exit(main())
