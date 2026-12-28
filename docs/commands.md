# Common commands

[All of the guide](README.md)

Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`. A command written short, as `pyrite open`, here or in what Pyrite says, is `.venv/Scripts/python.exe tools/pyrite.py open`, run in Pyrite's folder.

```bash
.venv/Scripts/python.exe tools/pyrite.py sweep
```

```bash
.venv/Scripts/python.exe tools/pyrite.py run
```

```bash
.venv/Scripts/python.exe tools/pyrite.py discover
```

```bash
.venv/Scripts/python.exe tools/pyrite.py sources
```

```bash
.venv/Scripts/python.exe tools/pyrite.py rescore
```

```bash
.venv/Scripts/python.exe tools/pyrite.py queue
```

`sweep` and `run` are what the dashboard's two buttons start. `discover` reads the boards without checking mail, and `--fresh` also re-reads postings it left out earlier. Once the settings that decide what's kept have changed, any board check reads again by itself the postings left out for their title or place that they'd now let in, and those left out for their score when the change could raise it, such as a lower `min_score`, so `--fresh` is seldom needed. It says how many postings it filtered out and why. That counts only the ones it met for the first time, since it passes over a posting it left out before, so after the first board check it also says what your filters leave out in all, which its JSON has as `left_out`. `sources` tests every watched board. `rescore` re-applies `search.toml` to prospects, so run it after changing filters. It gives each one that still passes its score and reasons again, and leaves out each one that no longer does unless you've acted on it: a note, a next step, **Tailor this one first**, a fit verdict or a status of your own such as **Undo pass**. Opening one isn't acting on it, and neither is Claude failing on it in a run. It names what it left out, which is kept under **Closed** with the reason and comes back once your filters take it again. Jobs past Prospects keep the score they were decided on. When an update to Pyrite changes how postings are scored, or you change the filters in `search.toml`, the next board check does this by itself before reading the boards, and the dashboard names what it left out beside when the boards were last checked. `rescore` copies the database into `data/backups/` first, as **Rescore now** does, and changes nothing if it can't. Both `rescore` and `discover` refuse while any run is going, and say which, and each shows as a run itself while it works. `queue` shows what the next run will work on, and `pyrite job <id>` shows one posting: on a terminal as words, with its notes, next step and timeline, and through a pipe or with `--json` as JSON with the board's text fenced off as data.

`run --estimate` says about how many Claude calls a run would make now, such as "About 6 to 26 Claude calls: 6 postings to judge, up to 5 drafts at up to 4 calls each.", with any limit of yours that would stop it, and runs nothing. It's the sentence **Run Claude now** asks with. On a terminal, `run` prints it before it starts, and Ctrl+C stops the run.

```bash
.venv/Scripts/python.exe tools/pyrite.py gaps
```

`gaps` lists the requirements your applications' notes keep calling gaps, raised by two applications or more and still in triage, each with the name to answer it by. `--min 1` includes the ones raised once, and `--all` also lists the answered ones and those already under "Unsupported". It answers them as [Gaps to answer](profile.md#gaps-to-answer) on the Profile tab does, and the dashboard's History keeps `facts.md` as it was:

```bash
.venv/Scripts/python.exe tools/pyrite.py gaps answer rust --yes "Wrote a CAN driver in Rust for the test bench" --section "Robotics and firmware"
```

| Flag | The gap is |
|---|---|
| `--yes "a fact"` | Closed, by that fact, with `--section` for where it goes |
| `--talk-past` | Small enough to talk past. `--fact` and `--section` add what you have done, and `--note` says what's missing |
| `--partial` | A partial gap, with the same three |
| `--no` | A complete gap, added under "Unsupported" (`--no "your words"` to word it) |
| `--na` | Not a real gap, with `--note` for why. Drafts still can't claim it |

`gaps forget <name>` puts one back in triage. Drafts you haven't sent that list an answered gap are flagged for rework on the dashboard.

```bash
.venv/Scripts/python.exe tools/pyrite.py status 42 rejected --note "Form email after the phone screen"
```

`status <id> <status>` moves a job as the dashboard's status buttons do, with an optional `--note` for its timeline: `new`, `shortlisted`, `applied`, `responded`, `interviewing`, `offer`, `accepted`, `rejected`, `ghosted`, `withdrawn`, `passed` or `closed`. It takes the dashboard's names too: `prospect`, `tailoring`, `waiting` and `replied`. `accepted` is an offer you took, as **Accept this offer** records it on the Offer page ([When an offer comes](applying.md#when-an-offer-comes)), and as there, only one at a time: while the one you took stands, `status <its id> offer` reopens it before another can be taken. `ready` and `needs_fix` aren't among them, since only the assay sets those, through `pyrite finish`. A job you've sent can't go back to `new` or `shortlisted`, where a run would rewrite the folder that records what you sent: `status <id> applied` reopens it as sent. The first `applied` does what **I applied** does: it schedules the follow-up and keeps a read-only copy of the documents in `sent/` ([After you apply](applying.md#after-you-apply)). It says so when the assay's last pass doesn't cover what it kept, and refuses while the draft is being rewritten or checked. If `sent/` already holds a copy that isn't the draft, and nothing on record says it was sent, it asks you to add `--keep draft` or `--keep sent` to say which you sent. A copy Pyrite kept on an earlier day is recorded as sent that day, and `--keep draft` records today. `--on YYYY-MM-DD` gives the day it happened, for one you record late, such as `status 12 rejected --on 2026-12-20`: no day to come, and none before the day you applied, before a reply, an interview or an offer on record for it, or before the posting was found for one you never sent. Give more than one number to move them all, as in `status 12 13 15 passed`: each is checked first, so one that can't move leaves them all as they were.

```bash
.venv/Scripts/python.exe tools/pyrite.py refresh 42
```

`refresh <id>` is **Refresh resume** from the command line: Claude rewrites that draft's resume, and it's kept only if it passes the assay ([Refreshing a draft](assay.md#refreshing-a-draft)). `--letter` rewrites the cover letter instead, `--again` writes the whole draft again from your master files, and `--ask "lead with the test rig"` gives Claude a line of your own.

`pyrite help` lists every command, and `pyrite help <command>` explains one. The rest are covered where they're used:

| Command | Covered in |
|---|---|
| `init`, `where`, `doctor`, `seed` | [Setting up](setup.md) |
| `demo`, `check` | [The README](../README.md) |
| `import-resume`, `folder`, `finish`, `generic` | [Writing the documents](documents.md) |
| `serve`, `open` | [The dashboard](dashboard.md) |
| `stop`, `backup`, `restore`, `tidy`, `export`, `health` | [Looking after Pyrite](upkeep.md) |
| `relocate` | [Moving for a job](dashboard.md#moving-for-a-job) |
| `add`, `skills`, `outlook` | [Finding and ranking postings](prospects.md) |
| `culture`, `fill`, `autofill`, `sent`, `outreach`, `note`, `prep` | [Applying and after](applying.md) |
| `code` | [Confirming with a code](profile.md#confirming-with-a-code) |
| `ai-usage` | [The AI usage review](ai-usage.md) |
| `mcp` | [Checking an agent's drafts](agents.md) |
| `triage`, `brief`, `usage` | [Scheduling and Claude runs](schedule.md) |
| `inbox` | [Reply detection](mail.md) |
| `worksearch` | [Work search for unemployment benefits](work-search.md) |

On a terminal, `discover`, `rescore`, `queue`, `job`, `check`, `finish`, `fill`, `gaps` and `usage` say what they found in a few lines of words. Add `--json` for JSON instead, which is also what they print whenever their output goes to a file or another program, so a script or a scheduled run reads the same JSON as before. `sources` prints its table either way, and JSON with `--json`.
