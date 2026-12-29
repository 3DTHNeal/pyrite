# The assay

[All of the guide](README.md) · Inside: [How the fact check works](inside-fact-check.md)

The assay is Pyrite's fact checker, named for the test that tells gold from fool's gold. `pyrite finish` won't mark a draft ready unless it passes checks that involve no AI. It blocks confidential terms, unsupported claims, numbers not in the fact bank, changed employers, titles or dates, a changed contact line, outside links and unfilled placeholders, and it enforces the page limits. Resumes are also blocked from naming a specialist term that isn't in your approved sources. If a blocked term is true of you, add it to `approved-terms.txt`. It can't catch a true fact twisted into a false impression, so reading each draft still matters.

## What it checks

Each rule here blocks a draft that breaks it, except where it says it only warns. [What it warns about](#what-it-warns-about) has the rest.

### Confidential names

- A draft may match no pattern under `forbidden`, and no capitalized name listed under "Do not use" in your sources.
- A pattern under `forbidden` that's a plain name, such as `Bluebird`, also blocks it as a plural and split anywhere by whatever can join a name: a space or two, a hyphen or dash of any kind, an underscore, a slash, or a full stop between letters.
- Plain words with a space between, such as `SkyLift 900`, are read the same way, and so is a name listed under "Do not use", except that a space splits a one-word name listed there only where neither side is a word of its own, such as "her", "on", "not" or "at": "night jar" is Nightjar, but "I worked with her on the reviews" doesn't name Heron, "I'm not able to" Notable, or "at las vegas" Atlas.
- A name run into a number or an underscore is still the name, so "SkyLift900" and "bluebird_v2" are blocked, and no approved term clears them.
- The first word of each sentence under "Do not use" is taken for a label, such as "Internal names:", or the start of a description, such as "Customer names", unless it stands alone on its line, is followed by a comma or starts a run of capitalized words, as in "- Bluebird" or "- Osprey Systems".
- Words in parentheses or quotes are taken for an explanation, so they aren't blocked. Neither is your own name, or a name your sources also state as fact, which `doctor` points out.

### What counts as a source

Your approved sources, minus the "Do not use" and "Unsupported" sections of `facts.md`, any `<!-- comments -->`, and lines starting with `#` in `approved-terms.txt`, which approve nothing. The posting never counts, and neither does its title. A resume that opens a bullet with a tool the posting names, and your sources don't, is blocked. A domain or email is a link unless your sources write it, so an employer called Booking.com or a skill called Socket.IO is fine once your sources name it.

### Numbers

- Digits must appear in your sources, outside your contact details: the digits of your phone number and zip code approve nothing.
- Numbers written as words from eleven up are blocked unless your sources use the same word, so write them as digits.
- A multiple or fraction is a measurement like any other: 8x, 3-fold, 3 times faster, doubling, twice as fast, cut in half, by a third, a "seven-figure" budget, a change in percentage points. Some other wordings only warn, such as "by more than half" ([What it can still miss](#what-it-can-still-miss)).
- A number keeps its scale: `$3M`, `$3 million`, `$3m` and `$3 mil` are all three million. Without a currency sign, a lowercase m or a letter after a space is left as a unit, since 30m is as often minutes and 300 K a temperature.
- A number written in a way that can't be anything else is read as that number: "USD900K", "$3.000.000" with dots for its commas, and "7_000 hours". "7.000 hours" is 7 to some and 7,000 to others, so either in your sources will do. "A 35-percent gain" is 35%, and the ones of "weekly 1:1s" count nothing.
- Your sources have to give such a number for the same thing. "Shipped 17.000 robots" still blocks when they give 17,000 only as crates. Where its digits alone wouldn't have blocked it, as with "a USD3M payroll" when the $3 million was a tooling budget, it warns instead, with the line that gives the number.
- Nothing is worked out for you: 42 s to 9 s doesn't approve "33 seconds" or "79%". Add a derived figure to the fact bank if you want to use it.

**The job's requisition number:**

- A cover letter may cite the job's own requisition number, as application forms ask: the board's id for the job, such as the `REQ-14879` that ends a Workday link or a Greenhouse job's number, and any number the posting labels as its requisition or job id.
- The digits of one with letters in it, such as 14879, count only after a label such as "requisition" or "job ID". So does an id of only digits shorter than seven, since it could pass for a measurement and a posting can call any number its job id: "Job ID: 40000" doesn't approve "$40000".
- A resume can't cite it, and nothing else in the letter is approved by it. A job you add by hand has an id Pyrite made up, which isn't allowed.
- This was the most common false alarm on numbers. A requisition number measures nothing, so letting it through costs nothing, while the alternative was a letter blocked for doing what the form asked.

**Where one blocks:**

- Under a block for a number or term, the job's panel quotes the fact a number most likely contradicts and names the honest ways past it: **Refresh resume** when Claude wrote the line and it isn't true, add it to your fact bank if it is (**Add it to your fact bank** opens Profile › Achievements with each blocked line written in as a fact, for you to make true and save, and isn't offered for a line your record goes against), or write the line as your fact bank does, giving a sum's parts, such as "3 PhD students and 2 MSc theses", rather than the sum.
- Confirming a line can't clear a number or a term.

### Unsupported claims

A sentence that a pattern under `unsupported` in `[guard]` matches blocks a draft, unless it denies the claim. A percentage is the same however it's written: a pattern with `35%` or `\d+\s*%` finds "35 percent", "35-percent", "35 per cent" and "35 pct", and one written with "percent" finds "35%".

A pattern that makes an exception, with `(?!12\b)`, `(?<!about )` or `[^%]`, is matched against the draft's own spelling only, so what you let by stays let by: write each spelling you mean into it. All of this is true of a pattern under `forbidden` too, and of **Test a sentence** on Off limits. A confidential figure that two patterns find is reported once.

### Disclaimers

A sentence may name an unsupported claim only to deny it: "I have not led that", or "the posting lists it, and I have not done it". A disclaimer under `[guard]` written with a straight apostrophe, as `"n't\\b"`, matches a curly one too, so "I haven’t" denies as "I haven't" does.

**Still a claim**, so blocked:

- "Led it with no delays", "Never failed an X audit", "No stranger to X", "Not a day went by without X" and "Led X, and I couldn't have done it alone" are still claims.
- "Teams that lack ISO 26262 certification hire me", "Few would say I lack ..." and "Who says I lack ...?" still claim it, and so do "I don't lack ...", "I never lack ..." and "I lack ... like I lack a pulse".
- A negative before a negated word or a comparison, as in "No field failures went unreproduced" or "Never reproduced fewer than 212 field failures", affirms the claim, so it's blocked.
- Any second negative in the clause that leads up to the claim or in the claim's own words, a failure, a lack or an escape included, as in "Never once failed to reproduce field failures", "No field failures I couldn't reproduce", "Never lacked safety certification" or "Not under 60 field failures": the message asks for one plain negative, as in "I have not ...".
- The idioms that praise with a negative:
  - a word for difficulty or doubt, as in "Never had trouble", "No problem reproducing", "Never had an issue", "Not green in", "Never doubted" or "Never worried about", or one after the claim, as in "Never found safety certification hard" or "Never let my certification lapse"
  - a word for difficulty, a failure or a shortcoming right after the claim a negative leads up to, as in "I have had no ISO 26262 issues", "... no ISO 26262 audit findings" or "I have no ISO 26262 gaps"
  - a verb a negative turns into praise, as in "I haven't forgotten", "I don't regret", "I can't count how many", "I can't wait to" or "I didn't expect to", and "I'd be lying if I said I hadn't"
  - a question with a negative in the claim's clause, as in "Who hasn't reproduced field failures?"
  - "I never tire of", and what a claim never did to you, as in "No ISO 26262 audit has ever stumped me" or "Not one ... got past me"
  - "my" after a negative of keeping, valuing or naming it, as in "I wouldn't trade my ...", "I don't take my ... lightly", "I'd be remiss not to mention my ..." or "Without my ..."
- A negative on others or on you that a first person takes back, as in "Not everyone has ISO 26262 certification, but I do", "Many candidates don't have it. I do.", "Others lack it; I don't" or "No other engineer held it; I was the first".
- A denial you take back later in the sentence or the next:
  - with what you go on to say you have, hold, earned or used, as in "I don't have ISO 26262 certification that I earned in 2019", "I lack it, but I do have it in practice", "I'm not certified, but I am in practice", "..., but I was in 2019" or "..., but I was at Lakeshore Instruments"
  - in words of its own that point back to it: a credential after "the", a word for having one or a word that shares its stem, as in "..., but I passed the exam", "..., but I got certified in 2019" or "..., but I am certified in practice"
  - with knowing it or being skilled in it, as in "..., but I know it well" or "..., but I'm trained in it"
  - with one of it you except, as in "..., except the one I earned", or "not" after a lack, as in "I lack ISO 26262 certification, not ISO 26262 experience"

**A denial**, so it may name the claim:

- A plain lack of your own, opening its clause, denies as "I have not" does: "I lack ISO 26262 certification", "I still lack ...", "I am missing ...", "I lack experience with ISO 26262", "Neither I nor my team held ..." and "ISO 26262 certification is something I don't have".
- What you go on to have that names something else, as in "..., but I am certified in CAN" or "..., but I am qualified for the role", still denies, and so does what you'd like or are working toward, as in "..., but I hope to get certified" or "..., but I'm studying for it".
- "I lack it, as I did at Lakeshore Instruments" compares with your own past, and still denies, while a negative on others compared with you, as in "Not everyone has ISO 26262 certification as I do" or "No one has more ISO 26262 experience than I do", says you have it, and so does "I don't have it as I did before", where "as I did" is "as I had it".
- "I haven't finished my ISO 26262 certification", "Many candidates have it; I don't", "I don't have it, but I will", "I don't have it, but I'd like to earn it" and "I don't have it, but I have worked with teams that had it" still deny.
- "I have not done X; is that a problem?" still denies, and so does a plain denial that gives a reason after "so" or "as", as in "I have never worked under ISO 26262 so it would be a stretch".

Also:

- When a sentence's negative doesn't deny its claim, the message says how to deny it plainly, as in "I don't have ...".
- A denial may use only the numbers of the line under "Unsupported" it denies, the line a pattern matching the denial matches, so a misread denial can't hide a number too: "Never reproduced fewer than 400 field failures" is blocked for the 400, and so is "fewer than 212" when 212 is another fact's, cited or not, or another line's.
- A line is reported once, however many of these find it, and a denial in one sentence still denies when another sentence of the draft claims the same thing.
- **Off limits › Test a sentence** reads a sentence the same way.
- Each line under "Unsupported" needs a pattern under `unsupported` to be blocked at all, and `doctor` names any line that none matches.

### Roles

Each role heading has to sit under the employer your master resume puts it under.

- A role line, written like a role heading in bold or plain text, such as `**Director** | Madison, WI | 2023`, `Principal Firmware Engineer at Lakeshore Instruments (Aug 2012 to Jun 2017)` or, employer first, `Madison Robotics: Principal Firmware Engineer` (with a comma, dash, `·`, `/`, `:` or brackets), has to match one role on record part for part: its title, place, dates or employer, in any order, with any separator. A date range may leave out the record's months, "Sr." stands for Senior and a state's name for its abbreviation.
- A title on record with a dash in it, "Staff Nurse - Intensive Care", passes in a sentence word for word, at its own employer and with its own dates.
- Under a heading for licences, such as `## Certifications`, a line such as `Registered Nurse (NMC), 2012 – present` may match a line your master resume lists under one. Only your master resume counts for that: a licence only your fact bank lists is blocked as before, and the finding says to add it to your master resume under a heading for licences. The job's panel doesn't offer to confirm it, and says why.
- Dates a sentence gives a role, such as "since 2017", "from 2017 to 2026" or "9 years as", have to be that role's, and a date beside an employer that the sentence doesn't join to a title has to be the employer's: "I worked at Larkmoor from 2008" is blocked when your record starts there in 2010. A role at an employer, as "my role at Larkmoor from 2016 to 2019", needs the dates of one role you held there, and of the one it names, where it names one.
- A cover letter's role headings are held to your record as a resume's are.

**An employer by its short name:**

- An employer your record names by its legal name, as `### NB Robotics Corporation`, may be named without its legal suffix (Corporation, Inc., Ltd, LLC, Co., GmbH and the like) or with the suffix shortened, as "NB Robotics" or "NB Robotics Corp.", and is then held to the titles and dates held there.
- It's read that way where what follows plainly isn't more of the name: the end of the clause, a date, "I" or "we", or a phrase about the job, as "at NB Robotics since 2023" or "at NB Robotics building motor control". A capital in the next phrase isn't part of the name either: "at NB Robotics in C++", "at NB Robotics, where I built the bench", "NB Robotics' Madison site" or "NB Robotics (warehouse robots)".
- A longer name is an employer your record doesn't have, with more words joined on in any punctuation, spacing or case, as "NB Robotics Labs", "NB Robotics freight in Madison", "NB Robotics (UK)", "NB Robotics (the freight arm)", "NB Robotics–Labs", "NB Robotics; Zento" or "NB Robotics and Partners". A town straight after the name, as "NB Robotics, Madison, WI", reads as one too, so write "in Madison". So is one with another suffix, as "NB Robotics, Ltd.", or a short name that two employers on record start with.
- A block for one that starts as an employer on record does quotes the one on record.

**A title claimed at an employer:**

- A title claimed at an employer in the same clause has to be one you held there, so "As Principal Firmware Engineer at Lakeshore Instruments, I built ..." is blocked when that wasn't your title at Lakeshore.
- So is a title claimed at an employer your record doesn't have, the company you're applying to among them: "I was Senior Firmware Engineer at Globex Automation", "I joined Globex Automation as ...", "... in my Globex Automation days", "My title at Globex Automation was ...", "My badge at Globex Automation said ..." and "Globex Automation's org chart listed me as ...".
- The same goes for the reader's company, named or not: "I'm one of your firmware engineers", "I work for you as ...", "... on your team" and "Your team hired me as ...".
- A person after "for" or "with" is no employer: "I was a firmware engineer for the CTO", "... for Dana Lee, the VP of Engineering", "... on the CTO's team".
- At the company you're applying to, and for the job's own title when your record doesn't hold it, a letter names the title only as the role applied for: "I am applying for the Staff Firmware Engineer role" and "As Staff Firmware Engineer, I would lead ..." pass, while "I was Staff Firmware Engineer at Acme Robotics" and "applying for the Staff Firmware Engineer role, which I held at ..." are blocked.
- A line that doesn't say whose the job's own title is, as in "When our nurse manager went on leave, I covered the role", draws a warning that says so, and one that reads as a denial is told how to deny it plainly.
- A pairing the check can't be sure of, such as an employer in another sentence ("I worked at Globex Automation. I was Senior Firmware Engineer there.", "I was Senior Firmware Engineer. That was at Globex Automation."), after "in", on a badge or a card that may be an event's ("My badge at Embedded World said ..."), or beside a title the line doesn't plainly claim, is a warning that quotes the line instead.

### Titles

A title anywhere in a resume or letter has to be one you held: from your role headings, your master resume's headline or a line of your sources that says you held it, or one of those with words left out, so "Principal Engineer" stands for "Principal Firmware Engineer".

- Leaving words out keeps the head noun and any word that lowers, shares or limits the title, so "VP of Engineering" doesn't stand for "Deputy VP of Engineering", "Founder" for "Co-Founder" or "Firmware Director" for "Firmware Director (Acting)", and a word after a title that raises it counts too, so "Principal Firmware Engineer, Senior" needs "Senior Principal Firmware Engineer".
- A title is read wherever a role noun heads it, in capitals or lowercase and in any field ("head of firmware", "a firmware director", "ex-CTO", "matron", "Senior SWE", "worked as a sonographer"), with "Sr.", "Dir." and "V.P." read as Senior, Director and VP.
- Whose a title is gets read from its own sentence only.
- The message for a block or a warning on a line that reads as a denial says how to deny the title plainly, and for a title with a word left out that your record's keeps, such as Deputy, it names the record's title.
- A title's words are terms like any other, whether the line is warned about or not, so a resume or an answer that names the VP of Engineering needs VP in `approved-terms.txt`, and a customer's name or a skill inside a title, as in "Succeeded the Zephyrix Account Director", blocks as it would anywhere; the message says that approving a title's word lets a draft name the title, not call you one.

#### Where a title blocks

In a draft, a title your record doesn't hold **blocks** where the line claims it in so many words:

- You as the subject of "was", "am", "became", "remained", "served as", "worked as", "joined ... as" or "promoted to".
- "Held the ... role", "hired me as", "made me", "my role as", "my promotion to", "former", "years as", "my badge said", "I made VP", "Title: VP of Engineering", "the VP of Engineering was me" or "(me)", and "VP of Engineering experience" after "my" or "years of".
- Your own name said to hold it: "Alex Rivera, VP of Engineering", also after a sign-off on the same line, or "Alex Rivera, who was VP of Engineering".
- The title opening a line or sentence, or after a verb with no subject, as a resume's bullets write it: "VP of Engineering for 3 robot launches", "Became their CTO", "Promoted to Staff Engineer".
- A clause right after it that says you held it: "My manager was the VP of Engineering, a title I held later", "..., which I became in 2021", "..., a role I took over when she left".
- A later clause or the next sentence that points back to it: "The VP of Engineering approved the plan; I held that title for 3 years", "...; eventually I held that title", "...; it was me", "... . Later I held that title myself.", "The VP of Engineering job went to me".
- A word that describes whoever holds the title doesn't hide any of these: "I was a hands-on VP of Engineering", "Served as a newly promoted VP of Engineering", "I am a results-driven VP of Engineering", "Well-regarded Director of Firmware for 3 robot launches" block too, while a word that hedges it, as in "a would-be VP" or "an unofficial VP", is a warning.

Where such a pointer follows several titles:

- Each of them blocks where your record holds none: "The VP of Engineering and the CTO approved the plan; I held that title".
- One your record holds leaves the others a warning: "I was a firmware engineer under the CTO; I held that title".
- Where the nearest is one the line gives you and your record holds, the pointer means that one, so "The CTO hired me as a Senior Firmware Engineer; I held that title for 3 years" passes. If it says the title came later or was someone else's first, as "...; later I held that title myself" does, it's a warning.

#### Where a title passes

It **passes** where the line plainly gives it to someone else, or to no one:

- The reader: "your VP of Engineering".
- Someone you reported to, worked with, hired or mentored, or someone named as holding it or doing something: "The VP of Engineering approved the plan", "My manager, the VP of Engineering, asked me ...".
- Someone whose you were: "I was the VP of Engineering's first hire".
- Someone doing or saying something after "As", as in "As the VP of Engineering asked, I ...", or in a clause about something else: "the bench the VP of Engineering approved", "the dashboards that 40 ward managers check", "when the VP of Engineering was hiring".
- People in the plural with no "I", "me" or "we" in the sentence.
- A goal: "I hope to become a director", "My target role is VP of Engineering", "VP of Engineering is my goal", though not "again", "and I reached it" or "which I held at Globex Automation".
- A plain denial or lack: "I was never Director of Firmware", "I lack a VP of Engineering title".

#### Where a title only warns

- Anything else is a **warning**, which doesn't block: the result quotes the title and its sentence and says what to check, as for "When the VP of Engineering left, I took the role", "...; I was her successor", "When the VP of Engineering left, the board picked me", "I was nearly promoted to VP of Engineering", "Not a manager, a director", "We, the directors, set the plan" or "I volunteer as a director of a robotics charity".
- Read each one: if it says you held a title you didn't, rewrite it; if the title is someone else's, or you held it, leave it, and for one you held, a line in your fact bank that says so, as in "Served as director", lets it pass.

#### Which titles your sources give you

In your sources it's the other way round: a title is yours only where a line plainly says so.

- That's a role heading, the headline, a role line, a line that opens with the title and goes on only with where, when or what ("Software lead on 3 robot launches", "Acting Firmware Director (interim, 9 months)"), or you, or no one, before "was", "became", "served as", "joined ... as", "promoted to", "held the title of" or "held the ... role" ("In 2022 I became Acting Firmware Director", "My title was ...").
- A line that opens with the title approves it whole, a first word no title on record has included, so "Tech lead on the billing rebuild" approves "Tech lead" but not "lead" alone, and "Aspiring VP of Engineering" approves no "VP of Engineering".
- A negative later on the line that denies another title or a thing still lets it approve the title, as in "Tech lead (not a people manager) for a team of 3", "I was not their manager" or "shipped with no downtime", while one that says something of the title or of anything else, as in "not officially", "never held", "no title" or "never missed a deadline", doesn't.
- A label before a title approves it only when it says the title was held, gives dates or names an employer on record: "Title: Acting Firmware Director", "2022 – 2023: Acting Firmware Director", "Northbridge Robotics: Acting Firmware Director".

These approve nothing, though a draft may repeat such a sentence word for word:

- A line that denies or hedges a title: "Never VP of Engineering", "Aspiring VP of Engineering", "VP of Engineering (offer)", "VP of Engineering in all but name", "VP of Engineering (self-titled)", "VP of Engineering, per my business card".
- One that says it was only sought, with a year as without one: "VP of Engineering (interviewed, 2021)", "VP of Engineering (second interview)", "VP of Engineering (runner-up)", "VP of Engineering (finalist, 2021)".
- One that gives it to someone else: "Staff Engineer Priya Shah reviewed my designs", "Mentor: Distinguished Engineer Lin", "hired Lin as Staff Engineer", "Dana Lee (VP of Engineering)", "Dana Lee - VP of Engineering", "VP of Engineering - Dana Lee", "VP of Engineering (my manager)", "VP of Engineering - my mentor", "Made Dana VP of Engineering", "Acting Firmware Director (Dana Lee, 9 months)".
- One that names it as a goal: "Objective: VP of Engineering", "Next role: Director of Firmware", "Director of Firmware (target)".
- One with a note in brackets that gives a year but no place, employer or word that lowers it, as in "VP of Engineering (turned down, 2021)" or "VP of Engineering (goal, 2027)".
- Every line under a heading for other people or goals, such as `## References` or `## Career goals`, and a title alone on its line, as `approved-terms.txt` lists a term: approving "VP" as a term lets a draft name the VP, not call you one.

#### The job's own title

- The job's own title may head a resume, as what you're applying for, and a letter may name it anywhere; in a resume's bullets it's a claim like any other.
- To head your resume with a title you didn't hold, such as the field you're moving into, list it under `headline_titles` in `[guard]`; it's approved on the `=` headline only, and an agent can't add one without you confirming it.

### Wins

- A resume or letter that claims a win your sources give only as a finalist, a nomination, a shortlisting, a runner-up or an honorable mention is blocked, with your source's line quoted: "Won the ICRA 2024 Best Paper Award" where your fact bank says "Best Paper finalist, ICRA 2024".
- A win is claimed with won, winner, award, prize or first place, or by naming the honour with any verb or none, as "Took Best Paper at ICRA".
- Each thing a sentence says was won is read, so a true win doesn't hide a false one beside it.
- Say what your record says, or, if the line is true, confirm it ([Confirming a line](#confirming-a-line)).
- An answer to an application's question is only warned about it, since it has no line to confirm.

### The company you're applying to

A resume names it only where your sources do, such as a former employer or a product you've used, since "Built data pipelines on Acme" reads as experience there.

In a resume, a letter or an answer, a title in a later sentence than the one naming the company, or after "; I" or ", and I", isn't read as held there, so "I am applying for the Data Analyst role at Acme Health. I spent eight years as a nurse" is fine. It's read as held there, and blocked, where:

- Its own sentence points back to the company, as "there", "for them", "on your team" and "at the company" do: "... I was a nurse there".
- It makes the reader or the company your employer, as "You hired me as", "They employed me as", "I worked under you", "I reported to you", "on that team", "in the same department", "As a former employee", and "your" right before the title or "of yours" right after it do, though not "on the same ward for six years" or "on the same team as Dana Lee".
- The sentence naming the company says you'd go back, as "rejoin" does.
- It comes after another employer your record doesn't have, named in the sentence before: "I worked at Globex Automation. I was a firmware engineer".

**Where a letter or an answer may name it:**

- A letter names it freely in its greeting, first paragraph and last paragraph, and draws a warning for naming it anywhere between, its first word alone included when your sources never use that word.
- An answer to an application's question names it only in a few wordings, such as "I want to join Acme" or "the role at Acme", and is blocked for naming it anywhere else unless your sources do ([Application questions](applying.md#application-questions)).

### Every line is checked

- Only your exact approved contact line is exempt, or, when a draft's contact line isn't that one, its own, which is blocked for that alone, with what it reads and what it should, and an indented heading counts as a heading.
- A date alone on its line is a letter's date, and on a resume it's a claim like any other.
- A unit written with a micro or ohm sign, such as µm or kΩ, isn't taken for a disguise.
- A draft is read as it prints, so an HTML comment inside a word or number, as in `ph<!---->d` or `4<!---->4`, doesn't split it past the confidential, claims and number checks.
- Notes come out before citations, as the builder takes them out, so a citation inside a note's markers, as in `<!-[#id]- ... -->`, leaves text that prints as written, and that blocks.

## What it warns about

It warns, without blocking, about wording that readers now take as machine-written or empty: em dashes, "spearheaded", "leveraged", "results-driven" and the like, and a cover letter over 350 words.

- It warns too when a draft states a fact line of your [AI usage review](ai-usage.md#when-its-lines-are-used) for a job that doesn't ask for AI skills, where those lines aren't a source, and about a title or employer it can't place, a line that doesn't say whose a title is, so you can read the line and decide ([Titles](#titles)).
- It warns too when a resume says you haven't done something listed under "Unsupported", since a resume is for what you have done, and when a draft still calls something "expected", "anticipated" or "in progress" by a month that has passed.
- Beside the result, the dashboard shows what share of the posting's skill terms the resume uses, and says so when that share is high enough to read as copied (above about 85%) or too low for a skills filter (below about 40%). With fewer than five terms in the posting it gives the share alone, since one term moves it too far to act on.

### A number said of something else

It warns when a number your sources give stands in a draft:

- Beside another noun than any source sentence gives it, as "Lead author of 2 papers" where your only 2 is "2 MSc theses".
- When your sources give it only in a date, as "Mentored 11 engineers" where your only 11 is in "(confirmed 2026-11-06)".
- In another unit than your sources give it, as "42 ms" where your fact bank says 42 s.
- As a percentage, an amount with a unit, or a number with no noun after it, said to measure something no source sentence gives it for, as "cutting test time by 40%" where your only 40% is "cut belt start-up overshoot about 40% on the test line".
- As an amount the draft takes the credit for alone, with secured, won, awarded, raised or led, when every source sentence that gives it says it was shared, as "Secured $450K" where your fact bank says you co-wrote the proposal and the lab director was PI.

Each quotes the source sentence: if the line is true, add it to your fact bank as you'd say it; if not, write it as the sentence does.

### More than the fact says

It warns when a line says more than the fact it rests on, and quotes both. A fact with a limit in it, a "not", "never", "only" or "someone else", backs only what it says was done: with "Studied for the PMP, but has not sat the exam", "Studied for the PMP" passes and "Holds the PMP" is worth a look, unless another fact says so plainly. The limit has to be in the same line of your fact bank, and the name or term has to be one no other fact gives, so a limit on one thing says nothing of another.

A line under "Unsupported" is read by its words too, as Claude's advice about a stretch is. A pattern under `[guard]` blocks what it matches; a claim it misses is worth a look, with your line quoted: with "People management or hiring" there, "Managed two firmware managers and owned the group's hiring" warns. A note in brackets isn't read, and neither is a line of one ordinary word, such as "Materials", which true lines use too: give that one a pattern.

### Under the wrong employer

It warns when a line stands under the wrong employer, and names both.

- Your master resume says whose each bullet and number is: a bullet moved under another employer, or "At Lakeshore Instruments I led a team of 7 engineers" where the record has that team at Northbridge Robotics, is worth a look, and so is a cited fact that names another employer.
- Two stints at one employer are one, and a number your sources give both is either's.
- It says nothing of a line that names no employer, or one only your fact bank holds with no employer beside it.
- On a resume it reads the roles at one employer the same way: a bullet your record has under one of them and the draft under another is worth a look, with both named, unless a source gives it to that role too.
- A letter's opening and closing may name the company, but "I have used Acme Robotics for years" warns there too unless a source names it.

### A job you've left, or a degree you don't have

It warns, and quotes the line:

- **A job you've left.** A sentence that says you still work at an employer your master resume has you leaving, as "I lead firmware at Northbridge Robotics", "My current employer, ..." or "I have worked at Lakeshore Instruments since 2012", or a summary's "currently leading firmware at Northbridge Robotics". An employer where one role goes on isn't one you've left.
- **Work going on when no job is.** Once every job on your record has ended, it warns of work said as going on now, whoever it's for: "my current role", "I manage a team of 7" or "currently leading firmware". Only leading people at work, or work of the kind on your record, counts. "I write firmware" says what you do for a living and is left alone, and so is what goes on beside a job, such as coaching a youth team, volunteering or code you write on weekends.
- **A degree unlike yours.** A line under a resume's Education whose degree, field, school, year or honors isn't on one line of your master resume's, with the nearest line quoted. "BS", "Bachelor of Science" and "bachelor's" are one degree, as "BSN" and "Bachelor of Science in Nursing" are, and a part may be left out.
- **A degree, honors or a clearance no source names.** "I hold a master's degree", "I graduated with honors" and "I hold a secret clearance". One the posting asks for, or somebody else's, isn't read as yours. An answer that is only a degree, "A master's degree in electrical engineering.", is held to your master resume as a line under Education is.
- **Whether you may work somewhere.** Citizenship, permanent residence, a green card, a visa, sponsorship, authorization to work and a clearance, where no source says so. A source counts only for you, for the country it names and up to the clearance it names: "Canadian citizen" doesn't back "I am a US citizen", nor "Secret clearance" a Top Secret one, nor one that has lapsed one you hold. Only you can say that.
- **A length of time in words.** "Two decades of firmware" and "over ten years in firmware", where the dates on your record come to less and no source gives it. For leading people, only the roles whose title does count. A role with no dates of its own has its employer's. For other work, only the roles your master resume says were that work do, where it says so of any: ten years on record with three of them at a dental office don't back "ten years in dental offices".
- **A thing it can't find on your record.** A letter's or an answer's sentence that says you did work with a paper, a talk, a patent, an award, a product such as an app, or a client or business of a named kind, where that thing is nowhere in your sources: "I published a paper on battery chemistry". The warning names what it couldn't find. Work told in other words than your record's, and anything personal, is left alone.

### On record, but not for that

It warns when what a draft says is on record somewhere, but not for that:

- **Only your master resume gives it.** A tool's name or a figure in a resume that your master resume or letter gives and your fact bank doesn't, such as "Rust" or "47%". The master is a source, so nothing is blocked, and one line in your fact bank, or an approved term, settles it for every draft. A percentage your facts' own numbers work out to isn't asked about.
- **Another language.** A line that plainly retells one fact and adds a programming language no fact it draws on names, with the fact quoted: "Built a C++ simulation of drive, battery and wheel slip" where the fact says Python, or no language.
- **Another tool.** A line of a resume that plainly retells one fact and has another tool where that fact names one, with the fact quoted: "from schematic to release in Altium" where the fact says KiCad. A tool added beside the fact's own, or put anywhere else in the line, isn't noticed.
- **A tool by another name.** C++, C# or Security+ where your sources have only C or "security", C where they have only C++, and a tool whose name is an ordinary word, such as Go, Access, React or Swift, where they have only the word. It asks this of 40 such tools, and of any other the posting names, always with a capital, in a resume or an answer.
- **Like nothing you've written down.** A bullet of a resume's work that shares almost no words with any line of your sources, such as "Rewrote the slowest parts of the motion planner in C++" where nothing mentions a planner. A long one that shares a few words with a line, and has others that none of your sources use, counts too.

It also warns of a figure written in a way the number check reads past, where no source gives that amount in any form: "twentyfold", "x8", "three times faster", "three quarters", "nine-tenths", "most of" or "nearly all of", "by more than half", "by about a third", "to a third", "2/3", "7-figure", "9.000.000 units" with dots for its commas, and "4O" with a letter for its zero. The warning says what each one is, "2/3, or 67%", and "8 of 12" or "from 40 minutes to 10" in your facts is enough to settle one.

A percentage of the same thing within ten points settles a rough share on its own side: 55% is "more than half" and 45% is "nearly half", while "about a third" needs one within five. "Most of" and "nearly all of" are asked about only as a result, as in "most of my students went on to college" or "nearly all of our clients renewed", not as a way of saying mostly, as in "most of my work was in C".

A share two of your numbers come to counts only where one line gives both for that same thing, as "7 of 21 releases" does; two dates or a row of sizes give none.

These don't block by themselves, since a true line can say the same of something else: "x8" is also a count, "2/3" a day or a pair of numbers, "4O" a model's name, and "4 figures" the drawings in a paper. The digits in one are still read, so "2/3" blocks when your sources have no 3 at all.

A letter or an answer may name the job's town to say you live near it or would move there. When it also claims a tie to the town or its state, such as that you grew up or lived there, or have family, friends or a home there, and no line of your sources says so, it warns and quotes the sentence.

Your address or a job there in your sources is enough for having lived there, on one line or over the several of one: `### Prairie Avionics | Fargo, ND` with the role's dates below it, or the town on a line of its own in your contact lines. A remote job isn't, nor is a line that only names the town, such as a client's plant there. A job says it for as long as it ran: one from 2004 to 2006 doesn't back "I have lived in Fargo for ten years" or "since 2015".

One line in your fact bank settles it for every letter. So does the sentence itself, written by hand under **Confirmed lines** on a line of its own with the town or state in it: a letter or an answer may then say it word for word, and it approves nothing else about the place.

It gives none of the warnings in this section while your fact bank has fewer than five lines.

## Allowing, approving and confirming

### Allowing a warning

- Each warning under **Worth a look** has **Allow**, which asks why it's fine and stops asking.
- A warning that quotes its whole line, of eight words or more, is allowed for that line in every draft; any other, such as a letter that runs long or a line cut short, for that draft only. A sent job keeps what was allowed when it went.
- A line that changes is asked about again.
- What you've allowed is listed under **Allowed by you** with your reason and **Stop allowing**, and is kept in `data/allowed-findings.json`.
- It blocks nothing and clears no block: a blocked line is confirmed, a number is added to your fact bank and a term is approved.

### Approving a term from a draft

Where a draft's findings ask about a term, the panel has **Approve** with the term's name. It asks how the term is true of you and for a code, adds both to `approved-terms.txt` (your reason as a `#` line, which backs nothing), checks the draft again and the other ready drafts with it. A term that stands only on a line your record goes against, such as an unsupported claim, has none: that line has to change.

### Confirming a line

A blocked title, role or win line that's true can be confirmed.

- The job's panel, under Documents, asks **Is this line true as written?** and lists each line that's the cause with **This line is honest** right under it, what confirming it wouldn't clear, and, folded, what it would; the verdict above points to the line rather than repeating its finding.
- A line that gives a title your record doesn't hold says which title it calls you and that it can be said as the work instead, with **Edit the draft** first; confirming it asks with that title and your record's titles named, and stays your choice.
- A line that claims a win says, in the same places, what your record calls it. A line confirmed for its title that claims a win your record calls less warns on every check, since you may have confirmed it before a win was checked.
- Under the lines, three points say what confirming allows, what's still checked and where it's kept, with the rest under **More**.
- Confirming asks for a code, as approving a term does ([Confirming with a code](profile.md#confirming-with-a-code)), except while a new workspace is still being set up, and writes the line into `facts.md` under **Confirmed lines**, where you can change it or take it off; taking one off needs no code. Then the draft is checked again by itself, with the full assay, as **Check again** would: it's ready only if it passes now, and the panel says so, or what still blocks it.
- A blocked [generic resume](documents.md#a-generic-resume) has the same button, and a line confirmed there clears no job's draft.
- Your other ready drafts are checked again with the line too, so a confirmation doesn't send them to **Check again** (see [Ready means the files on disk passed](#ready-means-the-files-on-disk-passed)).
- Neither Claude nor the daily run can add a confirmed line, since only the dashboard writes one, after the code.

**Where it holds:**

- A confirmation is tied to where the line sits, since the same words under another role, or in the summary, are another claim: it's written with a note of its place, as `- Firmware lead on 3 robot launches. <!-- where: resume, Experience › Northbridge Robotics › Firmware Engineering Manager -->`, the document and, for a resume, the section, employer and role headings above it, read without dates, bold or spacing, and the question and the panel name it.
- A draft line that reads the same, once bold, citations and spacing are left out, and sits under the same headings of the same kind of document, skips the title, role and win checks and nothing else, apart from the warning about [a tie to the job's town](#on-record-but-not-for-that); moved anywhere else, it's checked as before, and can be confirmed there too.
- One with no place, confirmed before places were kept or written in by hand, holds anywhere, as it always did, and taking a place off, or changing it, asks for the code as a new line does.

**What it doesn't cover:**

- Either way, its numbers, terms and citations still need their sources, "Do not use" and "Unsupported" stay absolute, and a confirmed line approves nothing on any other line.
- A warned line needs no confirming, since it doesn't block.
- Some lines can't be confirmed, and say why: one that names anything under "Do not use" or "Unsupported", or holds a link, a placeholder or hidden characters; one over 600 characters, which you split first; one that's only a title, perhaps with an employer, place or dates, since it would pass wherever a bare title stands; any while `facts.md` isn't one of the `approved_sources`; and any past the first 10 in one document, which the panel counts in one note with their line numbers.
- A heading or the `=` headline can't be confirmed: change your master resume, or use `headline_titles`.

## When a draft is ready

### Ready means the files on disk passed

`pyrite finish` is the only thing that marks a draft ready.

- If a draft's files change afterwards, the dashboard shows **Changed since checked** until you click **Check again** or run `pyrite finish <id>`.
- So does a change to your fact bank, approved sources or `[guard]` rules, and an update to the assay, since it can make it stricter: a pass records the checker's version, the assay package's with Pyrite's own rules', and a pass from before this was recorded counts as older.
- A change to the job's company or title takes a draft off Ready only while the draft still has the old words, and it says which. Checking again doesn't clear that: change the draft, or draft it again.
- A change to `posting.md` in the job's folder, the posting the draft was written from, takes it off Ready until it's checked again. The check reads that file and the job's text as it is now, so a skill copied from the first posting still blocks once the job's text has lost the line. It still blocks after a new draft is written from an edited posting, too: the old posting is read with the new one until a draft passes. A pass from before Pyrite kept what `posting.md` said isn't marked for it.
- A ready draft that fails a later check goes back to blocked.

**What Pyrite checks again by itself:**

- Three of these put themselves right: after an update, once a new month has begun, since a draft may speak of a job that has ended by then, or when lines were only added to `facts.md` or `approved-terms.txt`, such as a line you confirm as honest, a new fact or a term you approve, each ready draft whose pass was current until then is checked again by itself, with the full assay, and stays ready only if it passes. To do says how it went, and names any that no longer pass.
- An edit or a removal in either, and a change to any other source or rule, still mark ready drafts **Changed since checked**, for you to look at.
- After an update each blocked draft is checked again once too, in case an older version was wrong about it, as long as its files, its posting and the rules are as they were when it was blocked. It's the check **Check again** runs, with no Claude call.
- One that passes is built and goes to Ready to send, its timeline says the draft itself didn't change, and To do says how many came back. One that still fails stays as it was, with the same count of tries.
- The daily run doesn't rewrite a blocked draft until that check, which needs the dashboard open, has had its turn.

**Built documents:**

- Every built document in the folder is part of the pass, and `finish` builds only from the drafts there are, so a `_Cover_Letter_` document left from before you deleted `cover-letter.md` blocks until you delete it too. A document left under an older name, after the company's name or yours changed, blocks a check too, since nothing rebuilds or checks it.
- **Check again**, **Draft again** or `pyrite finish <id>` builds under the new name and then moves the old documents into the folder's `superseded/`, so they're kept but no longer part of the pass. A check that fails builds nothing, so its report lists nothing as put aside.
- After a change to your name, a draft that still opens with the old one fails until you change that line or draft it again, since **Check again** doesn't change drafts, and the message says so.
- Only a job's own employer names its documents, so `pyrite check <folder>` by path, or with `--company`, doesn't look at names, and neither does a check of a job you've applied to, whose documents are the record of what went.

### Drafts that keep failing

After `fix_attempts` failed assays (6 unless you set it under `[run]`), the daily run stops retrying a draft.

- The job's main button names what fixes it now, such as **Refresh resume**, or **Edit the draft** for one you edited by hand since Claude wrote it, since a rewrite starts again from your fact bank and your edit wouldn't be in it (Refresh's question says so too).
- The daily run and **Tailor these now** leave a blocked draft that still holds your edit alone, rather than write over it, and the field report names it; once Claude rewrites it, by **Refresh resume** for one, it's back in line.
- **Retry on the next run**, under **More**, gives the daily run another set of tries.
- A draft whose documents couldn't be built isn't retried at all, by the run in progress or the next, since a rewrite can't fix that, even one you picked: the card says what went wrong, and **Check again** builds it once that's fixed.
- When the PDF converter failed, the card says so rather than sending you to edit the draft. **Retry on the next run**, pressed after the failure, has Claude rewrite it anyway.
- A build that failed on a line of the draft, such as a role line with too many parts, names the file and stays in line, since a rewrite can fix that.

### Passed, with warnings

A draft that passes but draws a warning a rewrite can clear (a letter claiming terms outside your sources or borrowed from the posting, an em dash, filler wording, a long letter, or a resume using more than 85% of the posting's skill terms) gets one more Claude pass from the daily run, told to fix those and nothing else. If that pass fails the assay, or adds a title for you to check, the draft that passed goes back, warnings and all. The job's timeline says which happened, and names a title the assay asked about before the pass and no longer does. Warnings about a file from an older drafter are for you.

[Keeping an agent honest on hard data](technique.md) has the rules the check is built on, and a probe of 97 fabricated lines that measures how many it stops.

## What it can still miss

- A real number attached to the wrong claim at the same employer, unless your fact bank has ids ([Binding numbers to facts](#binding-numbers-to-facts)). One beside another noun than your sources give it, or in another unit, is warned about.
- A number from one to ten written as a word.
- A multiple or a share with words around it, "by more than half", "by nearly half", "by about a third", "to a third" or "three times faster", is only warned about, where "by half", "by a third" and "3 times faster" block.
- An invented skill written in lowercase or opening a sentence without the posting naming it.
- A role noun alone in lowercase with nothing before it that claims it, such as "the architect of the bench", and a word shaped like a job in lowercase with nothing around it that makes it one, such as "I was hired to be a radiographer."
- A job you've left said as one you hold, a degree that isn't yours, a right to work, years you haven't worked and a thing it can't find on your record only warn ([A job you've left, or a degree you don't have](#a-job-youve-left-or-a-degree-you-dont-have)), and only in the wordings it knows.
- A letter or an answer that tells work you never did in general words, such as "I turned a struggling team around", or with a thing outside the few kinds above, passes with nothing said, since a true sentence in your own words looks the same. So does a paper, an award or a client when your sources have another one of the same kind.
- Work said as going on after every job has ended passes when it leads nobody and shares fewer than two words with your record, such as "I care for patients" where your record says nursing.
- "Most of" and "nearly all of" with a result it doesn't know pass with nothing said.
- It reads denials by their wording, so a new way of praising yourself in the negative can get through.
- The job's own title is set aside in a letter and on a resume's headline, and the company you're applying to in a letter's opening and closing, so neither is questioned there. That holds only for what reads as a name: a title or company name from a board that's too long, or holds too many numbers, to be only a name doesn't excuse its numbers and terms when a draft repeats it.

**In a letter or an answer:**

- In a cover letter, a term your sources don't use, such as an invented title, employer or skill, is only a warning, since a letter names the role in its own words; read those warnings. One it plainly denies, as "I have not used Renesas encoders" does, is only yours to read, and isn't sent back to Claude.
- A letter and an answer may name the United States, and any town and state the job is listed in, where the clause only says you live there or near it, are moving or travelling there, or can be: "I live an hour from Duluth", "I can relocate to Minnesota". Any other clause that names one is held to your sources, as "I ran a plant in Duluth" and "I am licensed in Minnesota" are.
- An answer still blocks any other town, and a product or tool only the posting names.
- A confidential name, an unsupported claim or an invented number blocks a letter as it does a resume.

### Titles it reads wrongly

The title check reads the ways of claiming a title it knows. These it doesn't, and each stays as it is, since rules wide enough for them kept blocking honest lines too ([Decisions](#decisions)). Look for the first two kinds as you read a draft.

**Passes, and shouldn't.** Nothing is said of:

- The job's own title claimed without its name: "I already hold the title you're hiring for", "I hold this exact title today", "My current title is the same as this role's".
- A title said as the office: "I held a vice presidency", "During my directorship, I rebuilt the bench", "I sat on the board of directors". "I was a board member" blocks.
- A title at an employer you went to or came from: "I hope to return to Acme Robotics, where I was a Senior Firmware Engineer" or "I moved to Globex Automation, where I was ...". "I joined Globex Automation, where I was ..." blocks. An employer your sources don't name still draws the message about terms.

**Only warns, and should block:**

- A plain claim built another way: "The title I held was VP of Engineering", "My record as VP of Engineering speaks for itself", "A seasoned VP of Engineering, I know the stakes", "Colleagues knew me as the VP of Engineering", "I was promoted twice, the second time to VP of Engineering".
- A title said to have ended or gone on: "I no longer hold the VP of Engineering title", "I stopped being VP of Engineering in 2025", "I never stopped being a VP of Engineering", "I wasn't just a VP of Engineering; I was a builder". "I stepped down as VP of Engineering" blocks.
- A denial taken back: "I lack a VP of Engineering title, but I held the role for two years".

**Blocks or warns, and is honest:**

- "I was the ward manager's deputy" and "I was the ward manager's number two" block, even where your record has Deputy Ward Manager. "I was deputy to the ward manager" passes.
- "Candidate for VP of Engineering" under a letter's signature blocks. Say in the letter which role you're applying for.
- A title you didn't take warns: "I turned down a VP of Engineering offer to stay technical", "I was passed over for VP of Engineering", "I was a finalist for VP of Engineering".
- So does one held by people you hired, trained, led or briefed: "Two engineers I hired are now directors", "I trained new hires, some of whom became directors", "I led 7 firmware and test engineers as their manager", "I briefed directors and VPs on launch risk".
- A title in another word order than your record's, such as "Manager of Firmware Engineering" for "Firmware Engineering Manager", is blocked; write it as your record does.

## How well it works

`python tools/tests/test_assay_probe.py` runs the probe on a fresh clone and prints, for each class of fabrication, how many lines the assay stops, and how many honest inputs it blocks. Today it stops all 97 fabricated lines in the classes it promises to block, and blocks 0 of 16 honest inputs: 13 true restatements of the example's fact bank and the example's 3 passing drafts. It also blocks all 4 true but derived figures, on purpose, since it works nothing out. The tests fail if any of these counts moves, either way, so a change that catches less, or blocks more honest text, shows in review.

What the numbers don't mean: the lines are hand-written, by the same hand as the checks, against one fictional candidate. They measure this gate on these lines, not how much fabrication gets past it in general, and 0 false alarms means these honest lines pass, not that no true line is ever blocked. The limits above are measured too, and get through as documented.

## Decisions

Some gaps changed what a draft may say, so each was decided before it was fixed.

- **Titles.** A title is checked against the titles you held, not word by word, because every word of a false title is usually true on its own. Leaving words out is allowed, since "Principal Engineer" is a fair short form of "Principal Firmware Engineer", while adding or reordering words isn't. A title you're moving toward can head a resume through `headline_titles`, where a reader takes it as what you're looking for, and nowhere else, where it would read as a job you had.
- **Warn on ambiguous lines.** Whose a title is decided whether it was checked at all, and for seven rounds of fixes the rules that read it never settled: each round found about ten new lines that slipped through and ten honest ones that were blocked, and honest first drafts were still blocked. So a title blocks only where the line claims it in so many words, at an employer or with dates, and a line that doesn't say whose a title is draws a warning you read instead.
- **Warnings are yours to judge.** Pyrite supports your decision rather than making it: a warning is shown where blocks are, in the CLI and the job's panel, and the fewer, plainer rules for what blocks are ones a person can predict.
- **Confirmed lines.** A title, role or win line that blocks and is true is yours to confirm, one line at a time. A confirmation covers its exact line, rather than a title or a word, since a title approved anywhere would read as a job you had wherever a draft put it, and a bare title can't be confirmed for the same reason.
- **What a confirmed line covers.** A confirmation covers the title, role and win checks only: they're the ones that lean strict, while a number, a term or a citation the line holds is a claim of its own that the fact bank can approve, so it's held to the fact bank as on any line. It's left out of the sources so it can't approve anything else, and "Do not use" and "Unsupported" stay absolute, so a line that names what they list can't be confirmed at all, even as a denial: write that one with a plain "I have not ...".
- **Where a confirmed line holds.** A confirmation holds where the line stood when you confirmed it, on a resume under the same section, employer and role, so the same line under another role blocks again. One with no place noted, confirmed before places were kept or written into `facts.md` by hand, holds wherever a draft puts the line, so read where it lands.
- **The company you're applying to.** A letter has to name it, and a resume rarely does, so the exemption now follows that: a letter's greeting, opening and closing, and on a resume only what your sources say. Elsewhere in a letter it only warns, as other unfamiliar terms in a letter do.
- **The requisition number.** As under Numbers above: a letter may cite the job's own, since it measures nothing.
- **The length of a meeting you ask for.** "Could we take 30 minutes to talk?" claims nothing, so a letter may say how long. Only the length is set aside, and only where the sentence asks for a talk, a call or a meeting still to come: "I cut the weekly meeting to 30 minutes" is checked as before.
- **People you gave updates to.** "Gave project updates to the VP" and "presented results to directors and VPs" say who heard your work, not that you held the title, so they raise nothing. "Reported to" was read that way already.
- **Binding numbers to claims** was the largest gap: a number in the fact bank approved that number anywhere. It's closed for a fact bank that gives its facts ids, as [Binding numbers to facts](#binding-numbers-to-facts) says. It's opt-in, since it asks every draft to cite, and every existing draft would otherwise be blocked the day you update.
- **A model-based check that can only add blocks** waits on that. The false-alarm rate above is now measured, which is what it needed first: a reviewer that's wrong one time in five would cost more rewrites than the 0 of 16 the gate costs now.

## Binding numbers to facts

A number in your fact bank approves that number anywhere, so "Managed a team of 212 engineers" passes when 212 is your test count. To close that, give each fact an id, written at the end of its line in `profile/facts.md`, or press **Give every fact an id** in Achievements on the Profile tab:

```markdown
- Hardware-in-the-loop bench with 212 automated tests, run on every merge {#hil-bench}
- Managed a team of 7 firmware and test engineers {#team}
```

An id is lowercase letters, digits and hyphens, and states nothing, so its words and digits approve nothing. Once any fact has one, every sentence of a resume or letter that uses a number has to cite the fact it comes from, as `[#id]` after the sentence: `- Ran 212 automated tests on every merge. [#hil-bench]`.

The assay then checks, with no AI, that a fact it cites holds each of its numbers at the same value and scale.

- A number with no citation, a citation of an id your fact bank doesn't have, an id given to two facts, or a number its cited facts don't hold all block.
- Every line is read this way except your approved contact line, and dates and years need no citation.
- A full stop ends a sentence unless it ends an abbreviation such as U.S., i.e. or vs., so each sentence cites its own facts.
- Citations never print: the builder and the fill sheet drop them.
- The drafter is told to cite whenever your facts have ids, and a draft you edit by hand needs them too.

A year is a number from 1900 to 2100 standing where a year does:

- After a word such as "in", "since", "mid-" or "graduated", after a month, a quarter or a half, as in "Q3 2017" or "H2 2017", or after "the end of", "most of" or "as of".
- Before "onward", or in a range or list of years joined by a dash or "to".
- Alone as a part of a line after a name, as in "B.S., Computer Engineering, 2012", or ending a line after a degree or a school, as in "B.S. Computer Engineering 2012".
- Dating a phrase with no plural in it, as in "the 2020 robot launch", or in a list of years after "the", as in "the 2020 and 2023 robot launches".

"Ran 2017 automated tests", "ran 2017–2020 automated tests", "a fleet of 2017", "grew the fleet by 2017" and "grew the fleet (2017)" are counts, and need a citation. So does a number set apart after a label for an amount, or after words in lowercase, which could be one, as in "Fleet size, 2017", "Robots in fleet (2017)" or "Test count | 2017": where a number might be a year, the message says to write it as one, as in "in 2017".

The right numbers in another unit, such as 42 ms cited to a fact that says 42 s, are warned about and not blocked, with ids or without. The units it knows are of time, size, distance, weight and rate, spelled out or short, so "42 seconds" and "42 s" are one, and an amount your sources hold in another unit, as 60 minutes for an hour, isn't questioned. A number itself still has to be in your sources: 500 ms doesn't approve 0.5 s.

It still misses a number from one to ten written as a word. Answers to an application's own questions are bound too, and their citations and notes are taken out before they're shown or saved, and before a word or character limit is counted.

## Refreshing a draft

**Refresh resume** on a draft you haven't sent has Claude Code rewrite it for that posting, in the background. The assay and the build run afterward, and any errors go back to Claude, up to three tries. If it still fails, the earlier draft and its documents are restored. A rewrite that passes with a warning it can clear gets one more pass, as in the daily run, though the cover letter isn't this run's to change.

- Claude gets no tools at all: it hands the whole rewrite back in its closing message, with `notes.md` too if it changed them, and Pyrite writes the files. An answer with no resume in it is asked for again, and after three such answers the run fails and says so.
- While it runs, the previous draft is kept as `resume.previous.md` in the job's folder. If the run is stopped part way, as when the computer shuts down, the earlier draft goes back the next time you open the job, and what the run had written is in `set-aside/` there.
- It needs Claude Code installed and signed in. The demo refuses this, since a real run would spend your usage and overwrite the sample draft.

**Refresh cover letter** does the same for `cover-letter.md`, under the same rules: the letter is kept only if it passes, the earlier one is kept as `cover-letter.previous.md`, and the resume isn't touched.

- It's judged on the letter: on a draft blocked for its resume, its question says first that only **Refresh resume** or **Edit the draft** can clear that, a try is sent back with the letter's own findings only, and a new letter with none of its own is kept after that check, with the draft still blocked for its resume, rather than spending more tries.
- Its own findings are all but the resume's, so a new letter whose PDF runs past the page limit is retried too.
- On a ready draft it never leaves the draft blocked: if no try passes, the draft that passed goes back, and a resume that no longer passes, for a change to your sources, is said as that.
- Its failed tries don't count toward the daily run's tries at the job.

**Draft again** writes the resume, the letter and the notes from your master files, as the daily run first wrote them, for when the first run misread the posting. Claude isn't shown the draft on file, and has to hand back every document; the earlier ones stay in place until the new ones pass, and are kept as `*.previous.md`. Where the board has edited the posting since the last draft, the new one is written from the posting as it is now, and the old `posting.md` is kept in `set-aside/` in the job's folder. A line you wrote in `posting.md` stays there, and is read, as long as the board hasn't edited the posting.

Each of the three is counted on the Claude usage panel under its own name.

Each takes an optional line of your own, typed beside the buttons, such as "lead with the test rig" or "shorter, three paragraphs". It goes into the prompt as your instruction, apart from the fenced posting, and is followed only as far as the hard rules allow: a line asking for a claim your fact bank doesn't support is still blocked by the assay. `pyrite refresh <id>` takes `--letter`, `--again` and `--ask`.

A sent job's documents are the record of what went out, so none of these touch them.

Only one thing writes a draft at a time.

- None of them starts on a blocked draft while the daily run or **Tailor these now** is going, since that run may be writing the same draft, nor on a ready one while a run is still clearing its warnings, and neither does an edit or **Check again**: each says so, and works again once the run is done.
- **I applied** waits too, so what's kept as sent is never a draft half done.
- The other way round, a run leaves alone any draft one of these is rewriting or checking when its turn comes, and its report names it: "Left alone while you rewrite or check it: Acme (Staff Firmware Engineer)."

If you change `resume.md` or `cover-letter.md` in a text editor while one of these is going, your version stays and the rewrite is dropped.
