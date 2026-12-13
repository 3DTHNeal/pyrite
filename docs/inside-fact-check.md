# How the fact check works

[All of the guide](README.md) · [How it works](how-it-works.md)

The fact check, the assay, decides whether a resume or cover letter may be marked ready. It is plain code with no model in it: it reads a draft, compares it with what you wrote down as true, and returns errors and warnings. A draft with no errors passes, and the pass is sealed with hashes so that a later change to the draft, the facts or the rules shows. This page covers what goes in, how the text is read, the order of the checks, how the fact bank is parsed, why each family of checks has its shape, why the rules stay strict while you confirm the odd honest line, and how the catch rate is measured. [The assay](assay.md) lists every rule and [Keeping an agent honest on hard data](technique.md) sets out the technique; this page doesn't repeat them.

## Two layers

[`tools/assay`](../tools/assay/__init__.py) is a general package that knows nothing about resumes. Each function takes text and the evidence to judge it by, and returns what it found. It reads no files of its own choosing, starts no programs and opens no network connection, so the same input always gets the same verdict. [`test_assay_core.py`](../tools/tests/test_assay_core.py) holds it to that: it may import only itself and a short list of standard-library modules, and may not mention Pyrite.

The package is a mirror. It is kept and changed upstream, beside another tool that uses it, and copied here whole by a script there. [`mirror.txt`](../tools/assay/mirror.txt) records the version (1.7.0) and a SHA-256 digest of the modules, and `test_assay_core.py` fails if a module stops matching. So `tools/assay` is never edited in this repository: a change is made upstream and mirrored back, with a changelog note here when it could change a verdict.

[`checks.py`](../tools/pyrite/checks.py) is Pyrite's layer: the workspace's files and `[guard]` rules, the name and contact lines, titles and roles, a letter's date and requisition number, page limits and the seal. The package has a `titles` module for the upstream tool, but Pyrite doesn't use it: `checks.py` has its own, stricter `title_errors()`, for the reasons under [Strict rules, and confirming a line](#strict-rules-and-confirming-a-line).

## The life of one check

### What goes in

[`check_application()`](../tools/pyrite/checks.py) runs every gate over one application folder. It reads the drafts (`resume.md`, and `cover-letter.md` if present, which must be UTF-8); the approved sources under `[guard] approved_sources`, normally `facts.md`, `approved-terms.txt` and your master resume and letter; the heading source, your master resume, whose employers, titles and dates every draft must match; the `[guard]` rules; and the built documents in the folder. The company and title come from the job record. The posting is never evidence: it's read only for the job's requisition number, which a letter may cite, and to catch terms a draft borrowed from it.

`_sealed_sources()` reads each source once, as bytes, and takes both its text and its hash from that read, so a fact bank saved mid-check can't be recorded as the version the draft was judged against. The drafts are read the same way.

### The order the checks run in

[`check_text()`](../tools/pyrite/checks.py) checks one document. The order matters, because each step clears what it has judged so the next doesn't report it twice.

1. **Print it.** `printed()` takes out `<!-- notes -->`, then `[#id]` citations, the order the builder uses. The other order would let a citation inside a note's markers hide words that print (#280).
2. **Disguises.** `text.disguises()`, then a `___` blank, looked for before emphasis markers (also underscores) are folded away.
3. **Fold.** `text.matchable()` folds the draft and everything it's compared with, so every check below sees the same characters.
4. **Confidential names**, from `forbidden` and the fact bank's "Do not use".
5. **Unsupported claims**, then the double-negative checks in `checks.denials()`.
6. **The name and contact lines**, and a letter's signature.
7. **Set aside what may change**: the approved contact line, the job's title where a draft may name it, the company, a letter's date line and requisition number, and the words of names and denied claims already judged.
8. **Links and placeholders**, line by line.
9. **Titles**, with any confirmed lines blanked.
10. **Binding**, each number to the fact its sentence cites, once the fact bank gives ids.
11. **Numbers**, against the sources without their contact details, then the numbers inside denials.
12. **Specialist terms**, and terms borrowed from the posting.
13. **Wording warnings.**

[`check_drafts()`](../tools/pyrite/checks.py) then adds `check_resume_structure()` for a resume (roles against the master resume, the Experience and Education sections) and `prose_role_errors()` for a letter. `check_application()` adds what only the folder can say: a missing `notes.md`, documents under an older name (#316), a letter built from a draft that's gone (#281), and page counts.

### Errors, warnings and the verdict

An error blocks: the report's `ok` is `not errors`. A warning never blocks. The line follows one question: would this put something untrue or unchecked in front of an employer? So style is a warning (em dashes, the filler words in `CLICHE`, a letter over `LETTER_WORDS_MAX`, 350 words), and so are unknown terms in a letter, roles left out of a resume's timeline and a PDF whose pages couldn't be counted.

[`pipeline.finish_job()`](../tools/pyrite/pipeline.py) stores the report as JSON in the `check_result` column of `jobs` and moves the job to `ready` or `needs_fix`. It checks twice: the text first, so nothing confidential is built into a `.docx` even briefly, then again after building, since page counts exist only once the PDFs do. Each error is a full sentence quoting the offending text, because the same sentences go to you and back to Claude for a rewrite ([How Claude runs work](inside-claude-runs.md)).

| Key | What it holds |
|---|---|
| `ok` | True when there are no errors |
| `errors`, `warnings` | Sentences, in the order found |
| `overlap` | What share of the posting's skill terms the resume uses |
| `drafter` | Which drafter version built each `.docx` |
| `blocked_terms` | Terms a resume was blocked for as not in your sources |
| `old_names` or `superseded` | Documents left under an older name |
| `checked` | On a pass only: a hash of each draft and built document |
| `checked_sources` | On a pass only: a hash of each source, the `[guard]` rules and the checker's version |

A job keeps only its latest result, so [`blocked.record()`](../tools/pyrite/blocked.py) logs `blocked_terms` as an event, which feeds **Blocked words** on the Profile tab. [`words.check()`](../tools/pyrite/words.py) prints the verdict on a terminal.

## Reading text as a reader sees it

A zero-width space inside "Bluebird", a Cyrillic В for the B, or `**Blue****bird**`, which prints as one word, would each beat a naive pattern. The assay does two things about it.

**It reports the disguise.** `text.disguises()` makes it an error to have invisible format characters, a word spelled in look-alike letters from another alphabet, or a word that mixes alphabets. None belongs in text a person signs, and they fool screening software too. A unit such as µm sets a Greek letter beside Latin ones by design, so `text.UNIT` lets it through.

**It reads past it.** `text.matchable()` takes out notes, decomposes the text (NFKD, which also makes full-width digits plain), drops invisible characters and accents, reads ł or ø as the plain letter, folds look-alike words into Latin and takes out emphasis markers. The sources are folded the same way. So a disguised draft is blocked for the disguise and still caught for what it hid.

**How text is cut up.** Each check reads the unit that suits it:

- **Lines** for links, placeholders and the contact and name lines. Placeholders and terms go a line at a time so a bracket opened on one line and closed later can't hide the words between.
- **Sentences** for claims and terms, split after `.`, `!` or `?` and a space, and at line breaks. A denial is looked for within 300 characters either side of a claim (`DENIAL_WINDOW`).
- **Sentences with their citations** for binding: `checks._sentences()` won't split after an abbreviation such as "Inc.", reading only the last few characters before each stop (#385), and a citation after a full stop belongs to the sentence before.
- **Clauses** for denials and titles. A negative denies only what follows it in its clause, and a clause breaks at punctuation, at words such as "but" and "while", and at a new subject such as "I".

## How the fact bank is read

[`factbank.py`](../tools/assay/factbank.py) turns `profile/facts.md` into evidence:

- **Sections, at any heading level.** `split_sections()` runs a section to the next heading at its level or above, so subsections go with it.
- **"Do not use" and "Unsupported" approve nothing.** `EXCLUDED_SECTION` matches a heading that starts with "Do not use", "Don't use" or "Unsupported", so "Unsupported, so don't claim without new evidence" counts. `claimable()` cuts those sections out before anything reads the file, so listing "Bluebird" can't make it a word your sources use.
- **Comments say what goes in the file, not what's true.** `<!-- ... -->` comes out, and so does a `#` line in a `.txt` source.
- **Fact ids state nothing.** `{#id}` at a line's end names the fact for citations and approves no word or digit.
- **Contact details measure nothing.** `without_contact()` drops the Contact section and `@ ` lines before numbers are compared, so a phone number of (555) 010-0142 doesn't approve a team of 10.
- **Confirmed lines are no source.** Pyrite's `checks.source_body()` also cuts out "Confirmed lines".

`approved-terms.txt` is just another source, one term a line, whose words join the vocabulary the terms check reads.

The two absolute sections also become rules. Each capitalized name under "Do not use" is blocked by name (`checks.listed_terms()`), so a secret name is written once. A label such as "Internal names:", words in parentheses or quotes, and your own name are skipped. A name your sources also state as fact isn't blocked, since every draft stating that fact would fail; `pyrite doctor` names it instead. Each "Unsupported" line needs a pattern under `[guard] unsupported`, because claims are found by pattern; `checks.unenforced_claims()` finds lines with none for `doctor` to name.

## The families of checks

### Confidential names

**Guards against** a codename, unreleased product or customer reaching an employer. [`names.flexible()`](../tools/assay/names.py) makes a plain name match in any case, as a plural, split by anything that can join a name (`JOIN`: spaces, any hyphen or dash, underscore, slash, middle dot, a full stop before a letter) and respelled with digits (`DIGIT_FOR`: Blueb1rd). Most of these were ways past that the probe found ([What measuring it taught](technique.md#what-measuring-it-taught)). The first letter must stay a letter, and a digit stands for a letter only when no digit follows, so a name never matches a number.

### Claims, denials and negation

**Guards against** a claim the fact bank says isn't true. [`claims.unsupported()`](../tools/assay/claims.py) blocks each pattern match unless the sentence denies it. Denials are allowed because a good letter names a gap in one honest sentence, as the Globex notes plan. `claims.disclaimed()` wants a disclaimer within `DENIAL_REACH`, 3 words, before the claim in its clause, or a first-person denial after it that points back ("..., and I have not done it").

Negation is where the edge cases live. `NOT_A_NEGATIVE` reads praise as a claim ("never failed an X audit", "no stranger to X"). `checks.denials()` adds that two negatives affirm (#326, #354), a negative before a word for difficulty praises (#382, #398), and a question with a negative asks you to agree. A denial's words are set aside but not its numbers: `denial_errors()` lets it use only the numbers of the "Unsupported" line it denies (#284, #326), so a misread denial can't hide a number too.

### Numbers and their scale

**Guards against** invented or inflated measurements, the commonest fabrication. [`numbers.py`](../tools/assay/numbers.py) reads every number, percentage, spelled number and multiple as one canonical value (`value()`: 1.5M and 1,500,000 are both 1500000), and each must be in the sources at that value and scale, under the default `EXACT` policy.

A number keeps its scale, so `$3M` isn't the 3 the fact bank measured, but a lowercase m is a scale only after a currency sign, since 30m is as often minutes. Spelled numbers from eleven up are checked (`NUMBER_WORD`); one to ten are too common to police. A multiple is a measurement however it's worded. Nothing is worked out: 42 s to 9 s doesn't approve "79%", since arithmetic would let a model launder a derived figure. Years aren't set aside, so a resume date needs a source too.

What measures nothing is set aside first: the contact line, a letter's date line, the job's requisition number in a letter (an all-digit id shorter than `SHORT_ID_DIGITS`, 7, only after a label, so "Job ID: 40000" can't approve "$40000"), and the company's name, so a company called 3M isn't a number. The board supplies company and title, so `_as_name()` sets them aside only if they look like names: at most 6 and 12 words (`NAME_WORDS`) and one number.

**Binding** closes the largest gap left, a number approved anywhere because it's somewhere in the bank. Once a fact has an id, `binding_errors()` holds each sentence's numbers to the facts it cites with [`binding.unbound()`](../tools/assay/binding.py). It's opt-in, since it asks every draft to cite: see [Binding numbers to facts](assay.md#binding-numbers-to-facts).

### Links

**Guards against** a posting slipping a URL into a draft, and an invented portfolio. [`links.link()`](../tools/assay/links.py) blocks any address, email or domain-shaped word, with any ending, that the sources don't write. Listing endings would miss `.pro` and `.studio`; an employer such as Booking.com passes once your sources name it.

### Titles, roles and dates

**Guards against** a title or tenure the candidate didn't hold, built from real words. "Senior Principal Firmware Engineer" uses only words the sources use, so a word-by-word check passes it. `title_errors()` compares whole titles with `known_titles()`, those the sources claim for the candidate. Leaving words out is allowed, except a word that lowers a title, such as Deputy or Acting. `role_errors()` holds each role heading, and any line written like one, to the employer, title and dates the master resume gives.

Whose title it is decides whether it's checked, so "Reported to the VP of Engineering" passes and "Served as VP of Engineering" doesn't. A title the check can't place counts as yours in a draft and as nothing in your sources: a true line blocked costs a rewrite, a false title passed goes out under your name. The job's own title is set aside only on a resume's headline (#286), and `headline_titles` lets a title you're aiming for head a resume and nowhere else.

### The name and contact line

A resume or letter must hold `# <your name>` and, after folding, the exact `@ ` contact line your approved sources give, normally your master resume's. It's the one line that may carry your phone and email, so it's held to one form and then exempted from the link and number checks.

### Placeholders

**Guards against** an unfilled template: `[X]%`, `{{name}}`, TODO, TBD, XX, `<Company>` (`text.PLACEHOLDER`) and `___` (`text.BLANK`). Citations come out first, so `[#id]` isn't one.

### Page limits

`_pages()` asks `pdfinfo` for each built PDF's page count, or counts page objects without it, against `max_resume_pages` and `max_letter_pages`. A PDF it can't count is a warning, never a pass for zero pages.

### Specialist terms

**Guards against** an invented skill, or one copied from the posting. [`terms.novel_terms()`](../tools/assay/terms.py) flags a capitalized term, acronym or CamelCase name no source uses; at a sentence's start only an acronym, CamelCase or a title word stands out. `borrowed_terms()` flags the posting's named tools. These block on a resume and on an answer typed into an employer's form, which are claims, and only warn in a letter, which names the role in its own words.

## Worked example: one line of the Globex draft

The example has a deliberately bad draft, [`2026-11-globex-staff-firmware-engineer/resume.md`](../example/applications/2026-11-globex-staff-firmware-engineer/resume.md), for Alex Rivera's application to Globex Automation. The check finds 11 errors. Follow this line:

```text
- Reduced field defect rates by 83%.
```

1. **Read, printed, folded.** No notes, citations or disguises. Had it been typed with a zero-width space inside "defect", `disguises()` would add "contains invisible characters (U+200B)" and `matchable()` would still read "defect", so the errors below would stand.
2. **Confidential names.** No match.
3. **Unsupported claims.** The fact bank lists "Percentages for fleet uptime or field defect rates" under Unsupported, and `[guard]` enforces it with `(uptime|field defect)[^.]{0,60}\d+(\.\d+)?\s*%`, which matches "field defect rates by 83%". "- Reduced" holds no disclaimer, so: `Resume makes an unsupported claim: '- Reduced field defect rates by 83%.'`. Not being denied, its words stay in the body.
4. **Links, placeholders, titles, binding.** Nothing; the example's facts have no ids, so binding is off.
5. **Numbers.** The sources hold 35% and 25%, not 83%: `Resume has percentages not in the fact bank: 83%`.
6. **Terms.** "Reduced" opens the sentence and isn't an acronym.
7. **Verdict.** `ok` is false, so no `checked` hashes, and the job stays `needs_fix`.

Two families caught the line, on purpose. Change it and they separate:

| The line as written | What the check says |
|---|---|
| `Reduced field defect rates by 35%.` | Claim only: 35% is in the bank (a settling time), and without binding it's approved anywhere |
| `Reduced field defect rates by eighty-three percent.` | The claim pattern wants digits and misses, but the number check blocks "eighty" |
| `Never missed a field defect rate target of 83%.` | A claim: "never missed" is praise |
| `I have not measured field defect rates.` | Passes |

This line can't be confirmed as honest: no confirmation covers a claim or a number. The one line the dashboard would offer is the summary, blocked for the title "Staff-level firmware engineer", and even that is refused here, since `server._confirm_line()` confirms nothing in the demo.

## Strict rules, and confirming a line

The title and claim rules went through four rounds of bug fixing (merged in #349, #350, #375 and #396) and didn't converge: each round found about ten new edge cases, in both directions: honest lines blocked as well as false ones passed. On 2026-12-13 the owner decided to stop (#417, shipped in PR #416): the rules stay strict, and when they block a true line, you confirm that line.

- **Only title and role findings.** `checks.confirmable()` lists the lines causing them, asking the check itself: a line counts only if, with every other candidate confirmed, a finding remains that goes when this one is confirmed too. At most `CONFIRMABLE_LINES`, 10, are offered.
- **It's written into the fact bank.** `confirmed.add()` puts the line under "Confirmed lines" in `facts.md`, before "Do not use" so it can't land inside it, where you can read, change or delete it.
- **It waives only those checks, for that exact line.** Each confirmed row is blanked, as a single space (`UNCONFIRMED`) so every other row keeps its place, in the text that only the title and role checks read. Its numbers, terms and citations are checked as on any line.
- **Exact means as printed.** `confirmed.key()` compares bold, bullet and spacing aside, otherwise character for character, not the folded reading, so a line that prints differently is a different line.
- **It approves nothing else.** The section is cut out of every source.
- **Some lines never qualify** (`confirmed.refusal()`, `checks.ABSOLUTE`): one naming anything under "Do not use" or "Unsupported", or holding a link, placeholder or hidden characters; a heading, the headline or the contact line; one over `MAX_LINE`, 600 characters; and a bare title (`title_only()`), which would pass wherever a title stands alone.

A loosened rule changes every draft, and the rounds showed each loosening let something false through elsewhere. An approved title would read as a job you held wherever a draft put it. A confirmed line covers only itself, and you've read it. The cost, per [The assay](assay.md#decisions): a confirmed line isn't tied to where it sits, so read where a draft puts it.

## Loosening takes a person

Tightening is free. A change that lets drafts say more needs a one-time code, and [`confirm.py`](../tools/pyrite/confirm.py) decides what counts. `loosening()` compares a profile file before and after: a new approved term, an item off "Do not use" or "Unsupported", a new confirmed line, a dropped `forbidden` or `unsupported` pattern, a new disclaimer, source, ordinary word or headline title, a changed heading source, a higher page limit. `unblocked()` catches a "Do not use" name unblocked by any route, across files (#272). It's decided from the files, so the page can't talk its way out.

`require()` then sends a six-digit code to this computer's notifications naming the change, good once, for that change, for `LIFETIME_SECONDS` (120) and `TRIES` (5). A daily run that finds a profile file changed while Claude wrote stops, restores the draft and names what the change loosens (`daily._profile_unchanged()`). [How the dashboard is built and guarded](inside-dashboard.md) covers the page side.

## The seal and the checker's version

On a pass, `check_application()` stores `checked`, a SHA-256 hash of each draft and built document, and `checked_sources`, hashes of each source, of the `[guard]` rules (`seal.value_digest()`, key order aside) and the checker's version under `CHECKER_KEY`, "the assay". [`not_covered()`](../tools/pyrite/checks.py) hashes again and names what changed. The fill sheet says so at its top, Workday autofill refuses to type role text that didn't pass, and a reopened job goes back to ready only if the pass still holds. Confirming a line edits `facts.md`, so earlier passes show as changed too.

`CHECKER_VERSION` is `"1.7.0 + pyrite 9"`: the package's `__version__`, whose minor number rises whenever a verdict could change, and `CHECKS_VERSION`, which `checks.py` bumps whenever a change could turn a pass into a block or back. The comment above it records what each version changed. A draft passed by an older checker is flagged "The assay was updated after it passed the draft, and may judge it differently now". `DRAFTER_VERSION` versions the document builder, not the verdict.

## How the catch rate is measured

Both sets run with the tests, and a moved count fails them.

- **The probe**, [`test_assay_probe.py`](../tools/tests/test_assay_probe.py), adds fabricated lines in each class the check promises to block, one at a time, to the example's passing resume and letter, and counts each class stopped. It also counts honest lines blocked, as false alarms. [Measure the gate](technique.md#measure-the-gate) has the numbers and what they don't mean.
- **The title corpus**, [`test_title_corpus.py`](../tools/tests/test_title_corpus.py), holds nearly 200 honest lines that must pass and over 400 that claim an unheld title and must block, grouped by issue, plus a second persona, a nurse turned health-data analyst, so the rules aren't tuned to engineering alone. Each runs the production path: `check_drafts()` with the master resume as heading source, or `check_text()` for an answer. The fix rounds added their cases here, so no title rule can regress either way unnoticed.

[`test_assay.py`](../tools/tests/test_assay.py) pins each evasion found, and [`test_confirm_line.py`](../tools/tests/test_confirm_line.py) the confirmation rules. The sets are written by the same hand as the checks: they measure this gate on these lines, not fabrication in general.

## Around the check

- [`factsuggest.py`](../tools/pyrite/factsuggest.py), behind **Import facts** and **Interview me**, drops a proposed fact line whose numbers or terms its quoted passage lacks (`_rests_on()`), with the assay's own number and terms checks.
- [`gaps.py`](../tools/pyrite/gaps.py) turns recurring gaps into questions; a "no" adds an "Unsupported" line, which only tightens.
- [`coverage.py`](../tools/pyrite/coverage.py) counts fact lines that speak to what each kind of role asks for.
- [`facts.py`](../tools/pyrite/facts.py) and [`factsdoc.py`](../tools/pyrite/factsdoc.py) edit the fact bank a line at a time; `factsdoc.Section.kind` uses the assay's pattern for the excluded sections, so the Profile tab and the check agree.

[`quality.py`](../tools/pyrite/quality.py) judges whether a posting is a real opening, not a draft: see [How postings are ranked](inside-ranking.md).
