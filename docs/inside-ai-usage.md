# How the AI usage review is checked

[All of the guide](README.md) · [How it works](how-it-works.md)

The [AI usage review](ai-usage.md) turns records of how someone uses AI into lines fit for a resume, and keeps a model's judgment from becoming anything it can't back. Three rules hold it together. The evidence is counted by code, never written by a model. The review is the AI's judgment, checked line by line against that evidence with the same assay that checks drafts, and the user can hide a line but never edit one. And its lines are a source only where a job asks for AI skills. This page follows a review from the records to a draft, naming the module and function behind each step. The code is in [`aiusage.py`](../tools/pyrite/aiusage.py) and [`aiusage_review.py`](../tools/pyrite/aiusage_review.py).

## Counting the evidence

[`gather()`](../tools/pyrite/aiusage.py) writes `profile/ai-usage/evidence.md` from what `settings()` reads under `[ai_usage]` in `search.toml`, and nothing else; `problems()` names a setting that isn't a list of text, or lists more than `MAX_PATHS` (50). It refuses in the example workspace. The Profile section's drafter ([`sections/ai_usage.py`](../tools/pyrite/sections/ai_usage.py)) sets the three lists through `tomledit.edit_list()`, as other sections set theirs, and is saved by `profile.write()` like any Profile save: it refuses what `problems()` would name, an author that isn't an email address alone, and any key but the three. Its preview notes say which paths named don't exist or aren't folders, and which transcripts folders hold no `.jsonl` files (`_projects()`), looking only at what's named and reading nothing in it.

- **Transcripts.** `_transcripts()` finds the project folders of Claude Code's `.jsonl` transcripts (`_projects()`: the folder itself when it holds some, and each folder in it that does) and reads them with [Drillcore](https://github.com/3DTHNeal/drillcore)'s `sessions.read()`, which yields each prompt typed with its session and time, leaving out what the app wrote and a sub-agent's prompts. Only counts are kept: sessions, prompts, projects, and the first and last day. `_project_of()` folds a worktree into its project by the folder's name and leaves temporary folders out of the projects.
- **Repositories.** `_repo()` runs `git -C <path>` with `rev-parse`, `config user.email` and `log --branches --tags HEAD` only (`_git()`, with a time limit and no window), all of which read and none of which reach the network. The path is always absolute, so it can't be read as an option, and `GIT_SAFE` overrides what a repository's own config could make git start: `log.showSignature=false` with `--no-show-signature` (so no `gpg.program`), `core.fsmonitor=false`, and no pager. A commit counts when its author email is one under `authors`, or the repository's own `user.email`. `ai_named()` reads each `Co-Authored-By:` trailer against `AI_COAUTHORS`, an explicit list of nine AIs, the more specific first, each with the exact address its tool signs with and its exact names and bot accounts: an address decides alone, and a name only with an address that's a no-reply or bot address, or none. The message is read for its trailers and then dropped, and each commit is kept by its hash.
- **Pyrite's own runs.** `_runs()` counts the `claude_runs` table by kind, with tokens and estimated cost.

`evidence_text()` writes one figure to a line, `- label: figure and what it counts (where it came from) {#fN}`, where the source is the path as the user wrote it and `_numbered()` gives each its id in order (`FIGURE_LINE` reads one back). A total over several folders or repositories counts each prompt by its resolved project, session, moment and words, and each commit by its hash, so overlapping or repeated paths, worktrees and clones count once. A reason something wasn't read is always one of Pyrite's own sentences, never git's error text or an exception's. `figure_count()` counts the figures, and a review can't be written from evidence with none. No prompt text, commit message, file content or project name is ever put in the file, so none can reach the review run or a draft: the tests write a secret into every prompt and commit of their fixtures and check that it appears nowhere.

`gather()` then records the file's SHA-256 digest in `seal.json` under `evidence`, by `text_digest()`, which reads `\r\n` as `\n` so a checkout or sync that rewrites line endings breaks no seal (the example's files are also marked `-text` in `.gitattributes`). `evidence_problem()` refuses to review evidence whose text no longer matches, since counted evidence is never written by hand, and, outside the example, evidence that's the example's (`is_examples_evidence()`: its digest, or the `EXAMPLE_MARK` it carries).

## The review run

`aiusage_review.run()` is a Claude run of its own kind, `ai_usage`, that takes turns with the other runs that write (`tasks.WRITERS`). It gets the narrowest lane Pyrite has: `claude_code.command()` with nothing editable, which gives Claude no tools at all, started in an empty temporary folder so it reads no `CLAUDE.md`, settings or file of the workspace's. Its prompt is the instructions in `aiusage_review.md` and the evidence, fenced as `<untrusted_evidence>` with a note that it's data: the paths in it were typed by a person, and only Pyrite's counts surround them. It's given no fact bank, resume or transcript.

Claude hands `review.md` back in its closing message. `parse()` keeps the bullets under the five headings in `SECTIONS`, at most `MOST_LINES` (6) a section and `MOST_FACTS` (10) fact lines, and asks again for an answer missing a section.

### Each line against the evidence

`line_errors()` checks every line on its own:

1. **Length:** under `FACT_CHARS` (200) for a fact line, its citations left out, `LINE_CHARS` (500) for the rest.
2. **The assay**, as for an answer to an application's question: `checks.check_text(text, "answer", cfg, evidence, facts="", confirmed=frozenset())`. A fact line is checked against `fact_evidence()`, the figures alone with each source's path replaced by its kind ("Claude Code transcripts", "git log"), so no folder's name or a number in a path supports one. The evidence takes the place of the approved sources, so every number must be one it gives and every specialist term one it uses. The `[guard]` rules and the fact bank's "Do not use" and "Unsupported" still apply, so a confidential name or an unsupported claim is blocked here as in a draft. There's no fact bank to cite and no confirmed line to lean on. `_said()` rewords each finding to point at the evidence rather than the fact bank.
3. **Comparisons and claims**, by `comparison_errors()`. `CLAIMS` blocks, in any line, leading or teaching, expertise and frequency words, which no count shows. Nothing in the evidence measures anyone else: a line that compares (`OTHERS`: a group, a norm or a rank, or a comparative or superlative against anyone else) and gives a number or share (`QUANTITY`) is blocked, a comparison, or any line under "How it differs from typical use", must say it's judgment (`JUDGMENT`, as in "In my judgment"), and a fact line that compares is blocked.
4. **A fact line's figures**, by `fact_errors()`. It must cite the figures it states by id, `[#f3]`, every cited id must be one of `figures()`, and every cited figure's value must be stated. Each number must equal the value of a cited figure of its kind (a count, a date or an amount; a share is never one). The words that go with it (`_clauses()`: those after it to the next number or break, and for the first number after a break those before it) may include no word of the evidence's labels that isn't its figure's own, a count's unit must follow within `UNIT_REACH` (4) words, and a date's figure must be named somewhere in the line. Every word in the line must be a word of a cited figure (label, unit, kind of source) or in `FACT_WORDS`, a short list of joining words and plain verbs, so there's no room for a comparison, an adjective, a frequency or a path. `plain_line()` takes the citations off wherever a fact line is used, and `line_id()` ignores them.

A line that fails goes back numbered with its findings, fenced as quotes, while the lines that passed are shown so the fixes fit them (`fix_prompt()`). Up to `ATTEMPTS` (3) tries in all; a line that never passes is dropped, never kept or softened, and counted. If nothing passes, nothing is written and any earlier review stays.

### Writing and sealing it

`write_review()` is the only writer of `review.md`, and only the run calls it, with lines that passed. `review_markdown()` lays it out with Pyrite's own headings and a note saying whose it is. Then `seal.json` gets, under `review`: the digest of `review.md`, the digest of the evidence it was checked against, `rules_digest()` (a hash of the `[guard]` rules and every pattern `checks.blocked_patterns()` builds from them and from the "Do not use" names), the checker's version, when it was written and how many lines were dropped.

## Where it stands

`state()` reads the review and the seal and gives one of four answers:

| Status | When | Its lines count |
|---|---|---|
| `none` | There's no `review.md` | No |
| `broken` | `review.md`'s digest isn't the one recorded | No |
| `stale` | The evidence's digest, `rules_digest()` or `CHECKER_VERSION` differs from what was recorded, or it's the example's review outside the example | No |
| `sealed` | All of them match | Yes |

A broken seal is named by `seal_warning()` in every fact check, as a warning that never goes to a polish pass, and by `doctor_todos()` as a note in `pyrite doctor`; a stale review says why on its own section. There's no path that edits the review: the Profile section's drafter ([`sections/ai_usage.py`](../tools/pyrite/sections/ai_usage.py)) writes only `search.toml`, and only `transcripts`, `repos` and `authors` under `[ai_usage]`, and no `profile.write` file names anything under `profile/ai-usage/`. Changing those lists leaves the evidence and the review as they are, and the seal whole, until the evidence is gathered again. The way back from broken is a new run.

A stale review has a cheaper way back. `check_again()` in [`aiusage_review.py`](../tools/pyrite/aiusage_review.py) runs `line_errors()` over every line of it, hidden ones included, against the evidence and rules there are now, with no model. If all pass, `reseal()` records those digests and the checker's version in `seal.json`, with `checked`, when it was. If any fails, nothing is written and each is named with its errors. `review.md` and `hidden.json` are only ever read. It's refused for a broken review, the example's, evidence `evidence_problem()` won't have reviewed, or while a review is being written.

### Hiding without touching the seal

`line_id()` gives each line an id from its section and its words, so the same line written by a later run has the same id. `set_hidden()` keeps hidden ids in `hidden.json`, beside the review rather than in it, so the sealed bytes never change, and it accepts only an id the review holds. Showing a line asks for no confirmation code: codes guard changes to the user's own fact bank that let drafts say more (`confirm.loosening()`), and a shown line was checked against the evidence when it was written; showing it only undoes a hide.

`fact_items()` is the one way the lines leave this module: a sealed review's fact lines, less the hidden ones, each with its id, and nothing at all otherwise. `fact_lines()` is their text.

## Using its lines where they're called for

### Called for

`AI_TERMS` is the one list that decides whether a job asks for AI skills: each term's name, a pattern, whether it matches in any case, and for a word that's also something else, the sign that must stand beside it in the same sentence. `asked_for()` returns the names of the terms a text uses, in the list's order, reading one sentence at a time and passing over a sentence about AI in the hiring itself (`_HIRING`). Each pattern is matched with `(?<!\w)` and `(?!\w)` around it so only whole words count; short forms that are also ordinary words, names or units (`AI`, `ML`, `NLP`, `RAG`, `Claude`, `Copilot`, `Cursor`) only in capitals; and bare NLP, RAG, Claude, Copilot and Cursor only beside their sign, found in the sentence apart from the term's own words. `checks.review_called_for()` asks it of the job's title and posting (the job's description, or its saved `posting.md`). The posting is only searched: no word of it is followed, and the prompt names the list's own terms, never the posting's.

A generic resume has no posting, so its lean decides (`generic.leans_to_ai()`): the `AI_LEAN` lean, which `leanings()` offers while the review is sealed with a fact line to show, or a lean whose name `called_for()` matches. Only the name is read, so a section of facts that mentions a model in one line isn't a lean towards AI. `generic.finish()` reads the lean from the folder's `generic.json`, as it was when the folder was made.

### In the prompt

`aiusage.prompt_section()` adds a section, "Lines from the candidate's AI usage review", to the prompts of `daily.tailor_prompt()`, `refresh.prompt()` (Refresh resume, Refresh cover letter and Draft again), `answers.prompt()` and `generic.prompt()`. It says why the lines are there (the terms the posting uses, or the lean), gives the rule to use them only for that reason, with numbers exactly as written and nothing added, and lists them. It's empty when the job doesn't call for them or there are no lines, so Claude never sees them then. A writing run can't read them either way: `own_folder_only()` denies it every read outside its own folder, `profile/` included.

### In the fact check

[`_sealed_sources(cfg, ai=True)`](../tools/pyrite/checks.py) adds `source_text()`, the lines under a heading of their own, to the approved sources' text, with no entry in `approved_sources`, and records `lines_digest()` of them under `AI_REVIEW_KEY` (`profile/ai-usage/review.md`) in the hashes a pass keeps. `check_application()` passes `ai` from `review_called_for()`, or from the generic resume's lean, and so do the dashboard's draft editor (`drafts.preview()`, `drafts.confirmable()`) and the answers check (`answers.run()`).

The lines back only what they say: `review_only_errors()` finds, sentence by sentence, each number and term the sources hold only because of the review's lines (`split_source()` gives the sources without them), and blocks a sentence that uses one without stating a line that gives it (`states_line()`) or citing that line's `[#ai-...]` id. So the 168 of a line about commits can't back "Cut build times by 168 minutes".

`figure_scopes()` reads from the evidence what each total was counted over: the repositories with a commit, for a figure of all the repositories named, or the projects a transcript folder holds. `fact_items()` gives each line its `scope` from the figures it cites, and `source_text()` writes it under the line, where `split_source()` and `cited_text()` read it back, so "across 7 repositories" passes in a sentence that states the line. `prompt_section()` marks each total and says never to put it under one project or employer. `total_warnings()` warns, never blocks, on a resume that states one below a `###` or `####` heading, or in a section of projects, in a sentence that doesn't say what it covers (`SCOPE_SAID`, #507). A posting's draft gets one more go at it (`POLISH_MARKERS`). A letter, an answer, and a line you wrote into the fact bank yourself aren't read for it.

`sources_changed()` compares that hash again only for a pass that recorded it, so hiding a used line, a new review, or a review gone broken or stale shows such a pass as changed since it was checked, while a pass that never used the lines is untouched.

Once the fact bank gives its facts ids, every number in a draft must be cited, so `check_text()` gives the review's lines ids too: `cited_text()` finds them among the sources and writes each with `{#ai-<its id>}`, and they're added to the fact bank the binding check reads, under their own heading so the fact bank's last section doesn't take them in. With no ids in the fact bank, nothing changes. A draft that cites `[#ai-...]` where the lines aren't called for is told no fact has that id.

### Where they aren't called for

There, the lines aren't a source, so a draft that states one is judged like any other claim: it passes only as far as the fact bank supports it. Blocking it outright would block a line the fact bank holds in the same words, and passing it would make the review a source everywhere. So `review_use_warnings()` adds a warning that says why, for each fact line a document states (`states_line()`: a line of the draft gives every number the fact line gives and most of its longer words), and the verdict stays the fact check's. The warning isn't among `POLISH_MARKERS`, so no polish pass rewrites a draft over it: since Claude isn't given the lines there, a draft that states one was most likely written by hand.

A new source is recorded by its own hash rather than by the checker's version. `review_only_errors()` and the rules a review's lines are held to do change verdicts, so they came with `CHECKS_VERSION` 13: a draft passed before is shown as passed by an older checker, and a review checked before is out of date until it's run again.

## While a run writes

The files in `profile/ai-usage/` are in the snapshot a writing run takes (`claude_code.profile_snapshot()`) for a draft the review is a source for. Hiding or showing a line while the daily run writes one stops that run, as a changed fact does, since the draft would be checked against sources the run didn't start with. While it writes any other draft, it doesn't ([How Claude runs work](inside-claude-runs.md#when-the-profile-changes-mid-run)).

## The example's review

The example workspace has a review for its fictional candidate, written by hand since there are no records behind it. [`tools/seal_example_review.py`](../tools/seal_example_review.py) checks every line against the example's evidence with `line_errors()`, refuses if any fails, writes `review.md` as a run would and seals both files. `test_ai_usage.py` fails if the example's review isn't sealed, as it will be after a change to the checker's version or the example's rules, and says to run the script. `workspace._copy_example()` leaves `profile/ai-usage/` out of a new workspace, and in any other workspace `evidence_problem()` refuses the example's evidence and `state()` calls a review that's word for word the example's, or was written from or sits beside its evidence (`is_examples()`), out of date, with `pyrite doctor` saying to delete the folder, so the fictional figures never count as anyone's.
