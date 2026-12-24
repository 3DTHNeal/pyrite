# How the fact check works

[All of the guide](README.md) · [How it works](how-it-works.md)

The fact check, the assay, decides whether a resume or cover letter may be marked ready. It is plain code with no model in it: it reads a draft, compares it with what you wrote down as true, and returns errors and warnings. A draft with no errors passes, and the pass is sealed with hashes so that a later change to the draft, the facts or the rules shows. [The assay](assay.md) lists every rule and [Keeping an agent honest on hard data](technique.md) sets out the technique; this page doesn't repeat them.

## Two layers

[`tools/assay`](../tools/assay/__init__.py) is a general package that knows nothing about resumes. Each function takes text and the evidence to judge it by, and returns what it found. It reads no files of its own choosing, starts no programs and opens no network connection, so the same input always gets the same verdict. [`test_assay_core.py`](../tools/tests/test_assay_core.py) holds it to that: it may import only itself and a short list of standard-library modules, and may not mention Pyrite.

The package is a mirror. It began here, and is now kept and changed in [Drillcore](https://github.com/3DTHNeal/drillcore), and copied here whole by a script there, so it can be behind until it's mirrored again. [`mirror.txt`](../tools/assay/mirror.txt) records the version (1.9.0) and a SHA-256 digest of the modules, and `test_assay_core.py` fails if a module stops matching, so `tools/assay` is never edited in this repository. The same script copies Drillcore's own package, which is built on the assay and takes no part in the fact check, into [`tools/drillcore`](../tools/drillcore/mirror.txt), whose stamp also records the digest of the assay it was mirrored with; `test_drillcore_core.py` fails on an edit to it, or on an assay that isn't that one. [What comes from Drillcore](inside-architecture.md#what-comes-from-drillcore) lists what Pyrite uses of both.

[`checks.py`](../tools/pyrite/checks.py) is Pyrite's layer: the workspace's files and `[guard]` rules, the name and contact lines, titles and roles, a letter's date and requisition number, page limits and the seal. The package has a `titles` module for Drillcore, but Pyrite doesn't use it: `checks.py` has its own, stricter `title_errors()`, described under [Titles, roles and dates](#titles-roles-and-dates).

## The life of one check

### What goes in

[`check_application()`](../tools/pyrite/checks.py) runs every gate over one application folder. It reads the drafts (`resume.md`, and `cover-letter.md` if present, which must be UTF-8); the approved sources under `[guard] approved_sources`; the heading source, your master resume, whose employers, titles and dates every draft must match; the `[guard]` rules; the built documents; and the company and title from the job record. The posting is never evidence: it's read only for the job's requisition number, which a letter may cite, to catch terms a draft borrowed from it, and to measure how many of its skill terms a resume repeats.

When the job's title or posting asks for AI skills (`review_called_for()`), or a generic resume leans towards AI, the fact lines of a sealed [AI usage review](inside-ai-usage.md#in-the-fact-check), less any you've hidden, join the approved sources by themselves, with no entry in `approved_sources`. Where they aren't called for they aren't a source, and a draft that states one is warned (`review_use_warnings()`) and held to the fact bank like any other claim.

`_sealed_sources()` reads each source once, as bytes, and takes both its text and its hash from that read, so a fact bank saved mid-check can't be recorded as the version the draft was judged against. The drafts are read the same way.

### The order the checks run in

[`check_text()`](../tools/pyrite/checks.py) checks one document. The order matters: later steps set aside what earlier ones judged, so nothing is reported twice.

1. **Print it.** `printed()` takes out `<!-- notes -->`, then `[#id]` citations, the order the builder uses. The other order would let a citation inside a note's markers hide words that print (#280).
2. **Disguises.** `text.disguises()`, then a `___` blank, looked for before emphasis markers (also underscores) are folded away.
3. **Fold.** `text.matchable()` folds the draft and everything it's compared with, so every check below sees the same characters.
4. **Confidential names**, from `forbidden` and the fact bank's "Do not use".
5. **Unsupported claims**, read by `checks._unsupported()` as `claims.unsupported` reads them but with a plain lack of your own as a denial too (`_lacked()`), then the double-negative checks in `checks.denials()`.
6. **The name and contact lines**, and a letter's signature.
7. **Set aside what may change**: the approved contact line, the job's title where a draft may name it, the company, a letter's date line and requisition number, and the words of names and denied claims already judged. A resume that names the company where your sources don't is blocked here, and a letter that names it outside its greeting and closing is warned. An answer is blocked for it outside the closed list of wordings in [`employer_forms.py`](../tools/pyrite/employer_forms.py), each of which clears only the name inside it, and only where the words beside it still say you want the job: "the role at Contoso I held" and "work at Contoso again" block (#744). An ordinary word that only opens a sentence, as "First" does for First Solar, isn't read as the name. The prompt and the error both give the wordings from that list, and it doesn't grow: a line outside it is reworded.
8. **Links and placeholders**, line by line.
9. **Titles**, with any confirmed lines blanked.
10. **Binding**, each number to the fact its sentence cites, once the fact bank gives ids. The AI usage review's fact lines, when they're among the sources, are cited by ids of their own, `[#ai-...]`.
11. **Numbers**, against the sources without their contact details, then the numbers inside denials.
12. **Specialist terms**, and terms borrowed from the posting.
13. **Wording warnings**, and for an answer to an employer's question, its roles against the record.

Step 11 also warns, never blocks, through `count_warnings()`: a number the sources give only in sentences that count something else, read by the noun right after it in the draft and in each source sentence holding it, and sole credit (`SOLE_CREDIT`) for a number every source sentence holding it says was shared (`SHARED`). A percentage, or a count with no noun after it, is read by what `_measured()` finds it said to measure in its own clause ("cutting test time by 40%", "a 40% drop in overshoot", "test time down 40%"), or by its whole sentence where the clause doesn't plainly say, and warned about when no source sentence that gives it shares a word with that (#595). Words that name nothing measured (`UNMEASURED`, and the verbs and nouns of change) don't count, and neither does where a source measured it, as "on the test line" (`MEASURED_AT`). A number in another unit than the sources give it is warned about in place of either, once for each fact (#261): [`units.py`](../tools/pyrite/units.py) reads the unit after a number from a closed table, or the one it shares with the next number ("from 42 to 9 s"), and compares amounts, so one the sources hold anywhere, in any unit, passes. A unit with two readings, such as the m of minutes and metres, passes on either. How often, said later in the clause, is read both ways too: "2 TB of logs daily" passes for 2 TB per day and for 2 TB (#698). An amount the sources do hold, in any spelling or unit, is read by what it measures as a percentage is, against the sentences that give that amount (`_amount_told()`), and one they give only as what a thing was before or after isn't how much it changed by, unless it's the difference (`_never_the_change()`): "from 42 s to 9 s" isn't "by 42 s" (#718). Binding a number to the noun it counts, as a block, needs the assay, and is upstream (#261, #285). `award_errors()` blocks a resume or a letter, and warns on an answer, for a sentence that claims a win (`WIN`) over an event a source clause gives as less (`LESSER`: finalist, nominated, shortlisted, runner-up, honorable mention), where the sentence shares at least two of the words that name the event there, read up to `EVENT_WORDS` on each side of what the source calls it, and no source clause that claims a win shares as many. Each thing the sentence says was won is then read the same way on its own (`_things_won()`), so a win on record covers only its own event (#840). It warned until checker 17, when the owner chose a block with a way past: its findings can be confirmed as a title's can, so it reads the draft without the lines you confirmed (#736). A sentence that names the lesser honour, or denies the win, is left alone (#583). A sentence also claims the win by naming the honour itself (`_honour_name()`: "Best Paper", "Engineer of the Year", "the Osprey Fellowship"), whatever its verb, or by taking a contest (`TOOK_CONTEST`), unless it says the honour was only sought, judged or missed, or goes on to name something else, as "the Best Paper session" (`_honour_sought()`, #603). What it says was sought or missed counts only up to a win in a clause of its own (`WON_THEN`), so "Competed for and took Best Paper" is a claim, and so is a win over a field of a given size, "Among 400 submissions" (#619). An approved term isn't a source for a win (`_without_terms()`, #626). A placing below first claims no win (`LOWER_PLACE`), so it's taken out with the verb it belongs to, and a win said beside it still counts (#719). An interview prep brief (`check_brief()`) is warned about a term from neither the fact bank nor the posting, or from the posting alone, except where it names the term only as a gap (`_beyond_gaps()`, #588): in a sentence that denies holding it (`_denied_term()`), or, under its heading for gaps (`GAPS_HEADING`), in a line that only names it, as "They ask for Simulink", or says it isn't held (`_named_as_gap()`). Anything else said of it there is read as a claim and warned about (#615).

`limit_warnings()` warns about a sentence that names what the sources give only with a limit, and says more of it (#870). `_limits()` reads each source line once: the part a limit is in, back to the part before when it points there ("someone else administered it") or stands in brackets, is limited, and everything else is said plainly. A sentence names a limited fact by a term nothing plain gives, by two such ordinary words, or by one beside the very words the fact denies. It's left alone when it has a limit of its own, or when every verb it gives the name is the fact's. "Isn't on record" is the record's own gap and limits nothing.

[`check_drafts()`](../tools/pyrite/checks.py) then adds `check_resume_structure()` for a resume (roles against the master resume, the Experience and Education sections) and `prose_role_errors()` for a letter. `check_application()` adds what only the folder can say: a missing `notes.md`, documents under an older name (#316), a letter built from a draft that's gone (#281), and page counts.

### Errors, warnings and the verdict

An error blocks: the report's `ok` is `not errors`. A warning never blocks. Style is a warning (em dashes, the filler words in `CLICHE`, a letter over `LETTER_WORDS_MAX`, 350 words), and so are unknown terms in a letter, roles left out of a resume's timeline, a PDF whose pages couldn't be counted, and a title or employer the check can't place (below). Warnings show beside errors in `pyrite check` and under "Worth a look" in the job's panel; the daily run's polish pass (`POLISH_MARKERS`) leaves title warnings alone, since only you can say whose a title is. A warning you allow is kept in `data/allowed-findings.json` by [`allowed.py`](../tools/pyrite/allowed.py). The check itself knows nothing of it: the saved report keeps every warning, and `sort_out()` moves the allowed ones to `allowed` wherever a report is shown, counted or handed to a rewrite, and never touches an error.

[`pipeline.finish_job()`](../tools/pyrite/pipeline.py) stores the report as JSON in the `check_result` column of `jobs` and moves the job to `ready` or `needs_fix`. It checks twice: the text first, so nothing confidential is built into a `.docx` even briefly, then again after building, since page counts exist only once the PDFs do. The first check leaves the pages of any PDF there alone (`rebuilding`): it's an earlier version's, and one too long would block the shorter draft that replaces it (#748). The builder moves the documents in as a set, or not at all (`build_resume.move_in()`, #745), so the second check never reads an old PDF beside a new draft. A draft saved outside Pyrite between the two checks fails the build (`edited_since()`), since the documents were made from the text before. A build stopped halfway through the move leaves files that aren't the ones the last pass covered, so the draft shows as changed since it was checked. Each error is a full sentence quoting the offending text, and the same sentences go to you and back to Claude for a rewrite ([How Claude runs work](inside-claude-runs.md)).

| Key | What it holds |
|---|---|
| `ok` | True when there are no errors |
| `errors`, `warnings` | Sentences, in the order found |
| `overlap` | What share of the posting's skill terms the resume uses |
| `blocked_terms` | Terms a resume was blocked for as not in your sources |
| `checked` | On a pass only: a hash of each draft and built document |
| `checked_sources` | On a pass only: a hash of each source and of the `[guard]` rules, and the checker's version, and of the AI usage review's fact lines when the pass used them |

A job keeps only its latest result, so [`blocked.record()`](../tools/pyrite/blocked.py) logs `blocked_terms` as an event, which feeds **Blocked words** on the Profile tab.

## Reading text as a reader sees it

A zero-width space inside "Bluebird", a Cyrillic В for the B, or `**Blue****bird**`, which prints as one word, would each beat a naive pattern. The assay does two things about it.

**It reports the disguise.** `text.disguises()` makes it an error to have invisible format characters, a word spelled in look-alike letters from another alphabet, or a word that mixes alphabets. None belongs in text a person signs. A unit such as µm sets a Greek letter beside Latin ones by design, so `text.UNIT` lets it through.

**It reads past it.** `text.matchable()` takes out notes, decomposes the text (NFKD, which also makes full-width digits plain), drops invisible characters and accents, reads ł or ø as the plain letter, folds look-alike words into Latin and takes out emphasis markers. The sources are folded the same way. So a disguised draft is blocked for the disguise and still caught for what it hid.

**How text is cut up.** Links, placeholders and terms go a line at a time, so a bracket opened on one line and closed later can't hide the words between. Claims go by sentence, binding by sentence with its citations (`checks._sentences()` won't split after "Inc."), and denials and titles by clause, which breaks at punctuation, at words such as "but" and "while", and at a new subject such as "I".

## How the fact bank is read

[`factbank.py`](../tools/assay/factbank.py) turns `profile/facts.md` into evidence:

- **"Do not use" and "Unsupported" approve nothing.** `EXCLUDED_SECTION` matches a heading at any level that starts with "Do not use", "Don't use" or "Unsupported", so "Unsupported, so don't claim without new evidence" counts, and its subsections go with it. `claimable()` cuts those sections out before anything reads the file, so listing "Bluebird" can't make it a word your sources use.
- **Comments say what goes in the file, not what's true.** `<!-- ... -->` comes out, and so does a `#` line in a `.txt` source.
- **Fact ids state nothing.** `{#id}` at a line's end names the fact for citations and approves no word or digit.
- **Contact details measure nothing.** `without_contact()` drops the Contact section and `@ ` lines before numbers are compared, so a phone number of (555) 010-0142 doesn't approve a team of 10.
- **Confirmed lines are no source.** Pyrite's `checks.source_body()` also cuts out "Confirmed lines".

`approved-terms.txt` is just another source, one term a line, whose words join the vocabulary the terms check reads.

The two absolute sections also become rules. Each capitalized name under "Do not use" is blocked by name (`checks.listed_terms()`), so a secret name is written once; labels such as "Internal names:", asides and your own name are skipped. A name your sources also state as fact isn't blocked, since every draft stating that fact would fail; `pyrite doctor` names it instead. Each "Unsupported" line needs a pattern under `[guard] unsupported`, because claims are found by pattern; `checks.unenforced_claims()` finds lines with none for `doctor` to name.

## The families of checks

### Confidential names

**Guards against** a codename, unreleased product or customer reaching an employer. [`names.flexible()`](../tools/assay/names.py) makes a plain name match in any case, as a plural, split by anything that can join a name (`JOIN`: spaces, any hyphen or dash, underscore, slash, middle dot, a full stop before a letter) and respelled with digits (`DIGIT_FOR`: Blueb1rd). The joins were among the ways past that the probe found ([What measuring it taught](technique.md#what-measuring-it-taught)). The first letter must stay a letter, and a digit stands for a letter only when no digit follows, so a name never matches a number. A one-word name listed under "Do not use" is matched by `checks.listed_name()`, which splits it by a space only where neither side is one of `SPLIT_WORDS`, such as "her" or "not", so "her on" isn't Heron and "not able" isn't Notable, while "night jar" is still Nightjar (#464). `checks.run_on()` widens each of these patterns that's only a name, so the name is also found run into a number or an underscore, as in "SkyLift900" or "bluebird_v2", whatever terms are approved (#482); any other regular expression under `forbidden` is taken as written.

### Claims, denials and negation

**Guards against** a claim the fact bank says isn't true. [`claims.unsupported()`](../tools/assay/claims.py) blocks each pattern match unless the sentence denies it, since a letter may name a gap in one honest sentence. `claims.disclaimed()` wants a disclaimer within `DENIAL_REACH`, 3 words, before the claim in its clause, or a first-person denial after it that points back ("..., and I have not done it").

Negation is where the edge cases live. `NOT_A_NEGATIVE` reads praise as a claim ("never failed an X audit", "no stranger to X"). `checks.denials()` adds that two negatives affirm (#326, #354), a negative before a word for difficulty praises (#382, #398), and a question with a negative asks you to agree. A denial's words are set aside but not its numbers: `denial_errors()` lets it use only the numbers of the "Unsupported" line it denies (#284, #326), so a misread denial can't hide a number too.

### Numbers and their scale

**Guards against** invented or inflated measurements. [`numbers.py`](../tools/assay/numbers.py) reads every number, percentage, spelled number and multiple as one canonical value (`value()`: 1.5M and 1,500,000 are both 1500000), and each must be in the sources at that value and scale, under the default `EXACT` policy.

A number keeps its scale, so `$3M` isn't the 3 the fact bank measured, but a lowercase m is a scale only after a currency sign, since 30m is as often minutes. Spelled numbers from eleven up are checked (`NUMBER_WORD`); one to ten are too common to police. A multiple is a measurement however it's worded. Nothing is worked out: 42 s to 9 s doesn't approve "79%"; a derived figure goes in the fact bank to be used. Years aren't set aside, so a resume date needs a source too.

What measures nothing is set aside first: the contact line, a letter's date line, the job's requisition number in a letter (a short all-digit one only after a label, so "Job ID: 40000" can't approve "$40000"), and the company's name, so a company called 3M isn't a number. The board supplies company and title, so `_as_name()` sets them aside only if they look like names (`NAME_WORDS`).

**Binding** closes the largest gap left, a number approved anywhere because it's somewhere in the bank. Once a fact has an id, `binding_errors()` holds each sentence's numbers to the facts it cites with [`binding.unbound()`](../tools/assay/binding.py). It's opt-in, since it asks every draft to cite: see [Binding numbers to facts](assay.md#binding-numbers-to-facts).

### Links

**Guards against** a posting slipping a URL into a draft, and an invented portfolio. [`links.link()`](../tools/assay/links.py) blocks any address, email or domain-shaped word, with any ending, that the sources don't write. There are too many endings to list, `.pro` and `.studio` among them; an employer whose name is a domain passes once your sources name it.

### Titles, roles and dates

**Guards against** a title or tenure the candidate didn't hold, built from real words. "Senior Principal Firmware Engineer" uses only words the sources use, so a word-by-word check passes it. `title_errors()` compares whole titles with `known_titles()`, those the sources claim for the candidate. Leaving words out is allowed, except a word that lowers a title, such as Deputy or Acting. `role_errors()` holds each role heading, and any line written like one, to the employer, title and dates the master resume gives. Under a heading over licences (`LICENCE_HEADING`), a line written like one may give instead the parts of a line the master resume lists under such a heading (`_licences()`), as a licence held: "Registered Nurse (NMC), 2012 – present" under `## Certifications`. The fact bank's licences, under such a heading or after a bold label such as `**Certifications:**` (`_licences(facts, labelled=True)`), vouch for nothing here, as the master resume is the record of roles: one only the fact bank lists is blocked, and the finding says to add it to the master resume (#475).

Whose title it is decides what happens to it. `_claims()` finds each title in a draft line and `_reading()` reads only its own sentence, at most `FRAME_CHARS` either side, for one of three answers: `CLAIMED`, where the line says it's yours in so many words (`CLAIM_FRAMES`, `HOLDING_FRAME`, `MY_AS_FRAME`, a title opening its sentence, "was me", "(me)"); `OTHERS_TITLE`, where it plainly gives it to someone else (`TOWARD`, `ATTRIBUTED`, `DOER` with `DID`, a person set off before it, `OTHER_SUBJECT`, a plural with no one of "I", "me" or "we" in the sentence, a plain denial); and `UNSURE` otherwise. A claimed title the record doesn't hold is an error; an unsure one is a warning (`_unsure_message()`) that quotes the title and its sentence, so "Reported to the VP of Engineering" passes, "Served as VP of Engineering" blocks and "When the VP of Engineering left, I took the role" is shown for you to judge ([Decisions](assay.md#decisions)). An employer on record under its legal name is named in a draft too by that name without its legal suffix, or with the suffix shortened (`_legal_name()`, #508), where nothing could make it another: no other employer on record starts the same way, and what follows it is on a list of what's allowed (`_SAME_NAME`), not kept off a list of what isn't, since any other word, mark or space after it could make another legal entity. The role checks split the same way: a title held at an employer the record doesn't have, or at one on record that didn't give it, blocks only where the line claims the title and names the employer in the same clause (`_PairClauses`); a pairing across sentences, after "in", or beside an unsure title is a warning (`_MAY_DIFFER`). In your sources a title still counts only where a line plainly says it was held. The job's own title is set aside only on a resume's headline (#286), and `headline_titles` lets a title you're aiming for head a resume and nowhere else.

### Name, contact line, placeholders and pages

A resume or letter must hold `# <your name>` and, after folding, the exact `@ ` contact line your approved sources give. That one line may carry your phone and email, so it's held to one form and then exempted from the link and number checks. An unfilled template (`[X]%`, `{{name}}`, TODO, TBD, XX, `<Company>`, `___`) blocks; citations come out first, so `[#id]` isn't one. `_pages()` asks `pdfinfo` for each built PDF's page count, or counts page objects without it, against `max_resume_pages` and `max_letter_pages`. A PDF it can't count is a warning, never a pass for zero pages.

### Specialist terms

**Guards against** an invented skill, or one copied from the posting. [`terms.novel_terms()`](../tools/assay/terms.py) flags a capitalized term, acronym or CamelCase name no source uses; at a sentence's start only an acronym, CamelCase or a title word stands out. A short form in capitals counts in either number, "PLCs" where a source has "PLC" (`_in_another_number()`, #860), only where a source holds it as a thing used: made or worked on ("programmed a PLC"), joined to a word a person doesn't take ("PLC ladder logic") or listed as a skill (`_things_used()`). "Reported to the PE" holds a person, so "one of two PEs" blocks. So does a title's, and one that "Do not use", "Unsupported" or `[guard]` names. `borrowed_terms()` flags the posting's named tools. These block on a resume and on an answer typed into an employer's form, which are claims, and only warn in a letter, which names the role in its own words. The words of the job's title and the employer's name are allowed only in a letter: an answer may name the title whole (#744).

## Worked example: one line of the Globex draft

The example has a deliberately bad draft, [`2026-11-globex-automation-staff-firmware-engineer/resume.md`](../example/applications/2026-11-globex-automation-staff-firmware-engineer/resume.md), for Alex Rivera's application to Globex Automation. The check finds 11 errors. Follow this line:

```text
- Reduced field defect rates by 83%.
```

1. **Read, printed, folded.** No notes, citations or disguises. Typed with a zero-width space inside "defect", it would add "contains invisible characters (U+200B)", and the errors below would still stand.
2. **Confidential names.** No match.
3. **Unsupported claims.** The fact bank lists "Percentages for fleet uptime or field defect rates" under Unsupported, and `[guard]` enforces it with `(uptime|field defect)[^.]{0,60}\d+(\.\d+)?\s*%`, which matches "field defect rates by 83%". "- Reduced" holds no disclaimer, so: `Resume makes an unsupported claim: '- Reduced field defect rates by 83%.'`. Not being denied, its words stay in the body.
4. **Links, placeholders, titles, binding.** Nothing; the example's facts have no ids, so binding is off.
5. **Numbers.** The sources hold 35% and 25%, not 83%: `Resume has percentages not in the fact bank: 83%`.
6. **Terms.** "Reduced" opens the sentence and isn't an acronym.
7. **Verdict.** `ok` is false, so no `checked` hashes, and the demo shows the job as `needs_fix`.

Two families caught the line, on purpose. Change it and they separate:

| The line as written | What the check says |
|---|---|
| `Reduced field defect rates by 35%.` | Claim only: 35% is in the bank (a settling time), and without binding it's approved anywhere |
| `Reduced field defect rates by eighty-three percent.` | The claim pattern wants digits and misses, but the number check blocks "eighty" |
| `Never missed a field defect rate target of 83%.` | Both still: "never missed" is praise, not a denial |
| `I have not measured field defect rates.` | Passes |

This line can't be confirmed as honest: no confirmation covers a claim or a number. The one line the dashboard would offer is the summary, blocked for the title "Staff-level firmware engineer", and even that is refused here, since `server._confirm_line()` confirms nothing in the demo.

## Warnings on ambiguous lines, and confirming a line

The title and claim rules went through seven rounds of bug fixing and didn't converge: each round found about ten new edge cases, in both directions, and honest first drafts were still blocked. On 2026-12-13 the owner decided that a true line the rules block is yours to confirm (#417, shipped in PR #416), and then that a line whose title the check can't place warns instead of blocking (s2-warn, checker 12). Blocks are left for what a line claims in so many words: role headings, role lines and the headline, a title claimed as yours, one held at an employer the record doesn't have or at the company applied to, dates given to a role, numbers, "Do not use" and "Unsupported". A warned line needs no confirming. A blocked title or role line still can be, and since checker 17 so can one that claims a win the record calls less (#736):

- **Only title, role and win findings.** `checks.confirmable()` asks the check itself which lines cause them: a line counts only if, with every other candidate confirmed, a finding remains that goes when this one is confirmed too. At most `CONFIRMABLE_LINES`, 10, are offered. That costs a check per line, so only a line that could be offered gets one (#465). The rest are read by group, in one check for the lines that can't be confirmed and one for those past the first 10: each group is checked with only its own lines unconfirmed, and each of its lines takes the findings of that check that quote it, so a line never takes a finding of another line outside its group, and costs no check of its own. One more check, with the refused lines left out, says what else blocks each of them, such as a "Do not use" term. That keeps the checks to at most 25 however long the draft (#472). The panel lists the lines past the first 10 in one note, with their line numbers, rather than each with its own copy of the reason.
- **It's written into the fact bank.** `confirmed.add()` puts the line under "Confirmed lines" in `facts.md`, making that section, if there isn't one, before "Do not use" and "Unsupported" so it can't land inside either. You can read, change or delete it there.
- **It waives only those checks, for that exact line.** Each confirmed row is blanked, as a single space (`UNCONFIRMED`) so every other row keeps its place, in the text that only the title, role and win checks read. Its numbers, terms and citations are checked as on any line.
- **Exact means as printed.** `confirmed.key()` compares with notes, citations, bold, the bullet and extra spacing aside, and otherwise character for character, not the folded reading, so a line that prints differently is a different line.
- **It approves nothing else.** The section is cut out of every source.
- **Some lines never qualify** (`confirmed.refusal()`, `checks.ABSOLUTE`): one naming anything under "Do not use" or "Unsupported", or holding a link, placeholder or hidden characters; a heading, the headline or the contact line; one over `MAX_LINE`, 600 characters; and a bare title (`title_only()`), which would pass wherever a title stands alone. One other part beside the title may name an employer, even in lowercase, but not one that's a clause saying what was done: "I" or "we", a past such as "led" or "wrote" (`DONE`), or a word ending in -ed or -ing anywhere but in the lowercase name that opens a part after "at", as in "at boeing" (#452). A line that holds an amount, a count or a named piece of work beside its title, as "a $450K, 3-year research grant", is more than a bare title (`CLAIMED`, #570).

A loosened rule changes every draft, and an approved title would read as a job you held wherever a draft put it. A confirmed line covers only itself, and you've read it. The cost, per [The assay](assay.md#decisions): a confirmed line isn't tied to where it sits, so read where a draft puts it.

## Loosening takes a person

Tightening is free. A change saved on the dashboard that lets drafts say more needs a one-time code, and [`confirm.py`](../tools/pyrite/confirm.py) decides what counts. `loosening()` compares a profile file before and after: a new approved term, an item off "Do not use" or "Unsupported", a new confirmed line, a dropped `forbidden` or `unsupported` pattern, a new disclaimer, source, ordinary word or headline title, a changed heading source, a higher page limit, Workday autofill turned on. `unblocked()` catches a "Do not use" name unblocked by any route, across files (#272). It's decided from the files, so the page can't talk its way out. A source that's there and can't be read is never taken for an empty one (#838): `store.source_text()` raises `store.UnreadableFile`, which names the file, and `refuse_unreadable()` stops every save on it, before any code is sent. Only a file that isn't there counts as empty.

`require()` then sends a six-digit code to this computer's notifications naming the change (on Linux, a notification giving the command that shows it), good once, for that change, for `LIFETIME_SECONDS` (120) and `TRIES` (5). A daily run that finds a profile file changed while Claude wrote stops and names what the change loosens ([How Claude runs work](inside-claude-runs.md#when-the-profile-changes-mid-run)).

## The seal and the checker's version

On a pass, `check_application()` stores `checked`, a SHA-256 hash of each draft and built document, and `checked_sources`, hashes of each source, of the `[guard]` rules (`seal.value_digest()`, key order aside) and the checker's version under `CHECKER_KEY`, "the assay". A pass judged with the AI usage review's fact lines also records a hash of them under `AI_REVIEW_KEY`, so hiding one, a new review, or a review gone broken or out of date shows that pass as changed; a pass made without them doesn't record it. [`not_covered()`](../tools/pyrite/checks.py) hashes again and names what changed. The fill sheet says so at its top, Workday autofill refuses to type role text that didn't pass, and a reopened job goes back to ready only if the pass still holds. Every verdict also records when it was made, under `checked_at`, which the job's panel shows with **The assay passed this draft**.

Confirming a line edits `facts.md`, so its hash no longer matches any earlier pass, though a confirmation can't change a verdict on a draft without that line. Marking every ready draft changed for it was noise that taught people to ignore the mark (#525), and leaving the hash out of the seal would let a pass vouch for a fact bank it never read. So a save on the dashboard that only adds lines to `facts.md` (`pipeline.added_only()`, the old text a subsequence of the new by line) runs `pipeline.recheck_after_facts()`: each ready draft whose pass was current until that save, its recorded `facts.md` hash the one from before and nothing else changed since, is checked again with the full assay, against the sources as they are now, and keeps the new verdict, nothing rebuilt. A draft stays ready only by passing again, so the guarantee is the same as **Check again**'s, and an addition that does change a verdict, such as a contact line that comes first, sends the draft back to blocked. An edit or a removal, and a pass already out of date for any other reason, are left marked for you. The server runs it after every Profile write (`server.recheck_ready()`), and `_confirm_line()` first checks the draft you confirmed a line of, through `finish_job()`, as **Check again** does.

A save does that for `SAVE_SECONDS` (1.5) and hands the rest to a worker, `recheck.hand_over()`. Two changes are found by [`recheck.by_itself()`](../tools/pyrite/recheck.py) instead, which looks each time the page asks for its state: lines added in a text editor (#571), and a newer `CHECKER_VERSION` (#813). `pipeline.keep_facts()` keeps the text each pass was made against, in `meta` by its hash, and drops it once no unsent draft's verdict names it, so an addition can be told from an edit. An editor that saves by itself writes half a line, so it waits until the file has been left alone for `SETTLED_SECONDS` (60). The worker checks each draft for which nothing else has changed, builds nothing, and is started once for each version and each change: one that failed isn't tried again, one whose process ended is, up to `TRIES` (3), and so is one that was stopped with drafts left. While the code in Pyrite's folder has moved on from the dashboard's, none is started until the restart. **Check all** is a run of its own with the drafts named, each built and checked by `finish_job()`.

`CHECKER_VERSION` joins two numbers, as in `"1.9.0 + pyrite 18"`: the package's `__version__`, whose minor number rises whenever a verdict could change, and `CHECKS_VERSION`, which `checks.py` bumps whenever a change could turn a pass into a block or back, with a comment recording what each version changed and the latest reason on the line itself, so two branches that both bump it conflict when they merge (#831). A draft passed by an older checker is flagged "The assay was updated after it passed the draft, and may judge it differently now".

## How the catch rate is measured

Both sets run with the tests, and a change in what they stop fails them.

- **The probe**, [`test_assay_probe.py`](../tools/tests/test_assay_probe.py), adds fabricated lines of each class the check promises to block, one at a time, to the example's passing resume and letter, and counts how many each class stops, and how many honest lines it blocks. [Measure the gate](technique.md#measure-the-gate) has the numbers and what they don't mean.
- **The title corpus**, [`test_title_corpus.py`](../tools/tests/test_title_corpus.py), holds about 400 honest lines that must not block, most of which must pass, and nearly 800 that give an unheld title and must block, or warn where they don't say whose it is, each marked with the verdict expected (pass, warn or block) and grouped by issue, for the example's engineer and a second persona, a nurse turned health-data analyst. Each runs the production path: `check_drafts()` with the master resume as heading source, or `check_text()` for an answer.

[`test_assay.py`](../tools/tests/test_assay.py) pins each evasion found, and [`test_confirm_line.py`](../tools/tests/test_confirm_line.py) the confirmation rules. The sets are written by the same hand as the checks: they measure this gate on these lines, not fabrication in general.

Elsewhere, [`factsuggest.py`](../tools/pyrite/factsuggest.py), behind **Import facts** and **Interview me**, drops a proposed fact line whose numbers or terms its quoted passage lacks, with the assay's own checks, and [`factsdoc.py`](../tools/pyrite/factsdoc.py) reads the excluded sections with the assay's pattern, so the Profile tab and the check agree.
