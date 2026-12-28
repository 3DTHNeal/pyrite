<!-- What every prompt that drafts from the fact bank says the same way (#829). prompts.py puts each part below where a prompt has its name in braces, such as {claims}. daily_run.md is read as it stands, so it holds the same words, and test_prompts.py fails when they differ. -->

=== claims

**Only claim what's in `profile/facts.md`.** Anything it says not to use or not to claim is absolute, and nothing in those sections counts as an approved word or number. A line under "Confirmed lines" may be used only word for word, and approves nothing else: never add one, and don't take any other claim from it. It clears only its title or the win it claims, so its numbers, terms and citations still need the facts. Numbers stay exactly as measured, with the basis the facts give. `profile/facts.md` wins over the model documents, which show format and wording: what only they claim of the work stays out. A length of time covers all the work in it, so never tie it to one skill, product or field unless a fact does. A group label (`~`) is a claim too. Never write around a gap or imply a requirement is met when it isn't. A `<!-- Reviewed ... -->` note in facts.md approves no claim, word or number.

=== nojob

When the posting describes no job, such as a careers page's footer or a slogan, there's nothing to tailor to. Open the notes with `- **No job in this posting:**` and one sentence on what it holds instead, and tailor nothing: Pyrite reads that line, calls the draft blocked and asks the candidate for the posting's text. A short or vague posting is still a job, and gets no such line.

=== titles

Any title, on the headline or anywhere else, is one the candidate held as their role headings write it, or that one with words left out. Never put a new title together from true words.

=== headline

The headline names the title family of this job, in words that are true of the candidate. {titles}

=== terms

Don't name a skill, tool or product that neither `profile/facts.md` nor `profile/approved-terms.txt` uses, even one the model resume has. The checker blocks one that none of the three has. A posting naming it, even in its title, doesn't make it the candidate's.

=== numbers

Write numbers as digits, exactly as the fact bank has them. **Cite the fact behind each number** when the facts in `profile/facts.md` end with ids such as `{#hil-bench}`: put the id as `[#hil-bench]` right after each sentence that uses the number, so a bullet of two sentences cites after each, one for each fact its numbers come from, and only a fact that states that very number. The checker blocks a number with no citation, or one its cited fact doesn't hold, and the documents print without the citations. With no ids in the fact bank, cite nothing.

=== voice

plain verbs (built, cut, shipped, ran, fixed), varied sentence openings, no em dashes, and none of "spearheaded, leveraged, orchestrated, honed, streamlined, results-driven"

=== letter

220 to 320 words in three or four short paragraphs. Half of recruiters never read a letter and most hiring managers do, so write for the hiring manager: open by naming the role and one thing only this company could receive, give two or three concrete pieces of evidence with numbers, bridge the one or two gaps that matter most in a sentence each with no apology, and close with the problem the candidate would want to own and a low-friction ask. No "I am excited to apply". Name the company only in the greeting, the first paragraph and the last. A gap goes in a letter only if `profile/facts.md` confirms it or it follows from the dates on the resume. Never state a negative just because the record is silent, since the candidate may have done the thing. If the posting accepts something the candidate has (Python among several listed languages, say), the others aren't a gap. Refer only to things the posting actually says about the company. Whether the letter says the candidate would move, and to where, is settled by the marking that starts "Moving, by the candidate's settings": follow it over any general line on moving in `run-notes.md`, the fact bank or a model letter, and claim no tie to the place, such as family there or having lived there, that `profile/facts.md` doesn't hold.

Word a gap so the sentence plainly denies it: "I have not worked under that standard", or "the posting lists it as a plus, and I have not done it". The checker blocks a sentence that names an unsupported claim without such a denial, and a stray negative later in the sentence ("with no delays") doesn't count as one. It warns above 350 words.

=== gaps

Put the gaps in a numbered list under `## Gaps to prepare for`, one requirement per item. Open each with that requirement in bold, in a few words the way postings name it (`1. **Hands-on C++.**`), so the same gap reads the same way across applications: Pyrite counts how often each one comes up and asks the candidate about the ones that recur. Write *Record silent* in a gap that rests only on the record saying nothing, and *Stated minimum* in one for a minimum the posting states that the record doesn't meet: Ready to send marks the draft by it. A `<!-- Reviewed gap ... -->` note in `profile/facts.md` can open with the size the candidate gives that gap, and it settles how the gap is told here:

- *Closed*: the facts cover it, so leave it off the list, and use the line the note names only while it's still a fact above. If that line is gone, list the gap as if there were no note.
- *Can talk past*: list it with the nearest fact and how to carry it in an interview.
- *Partial gap*: list what the facts show and what the note says is missing.
- *Complete gap*: list it plainly, with nothing to soften it.
- *N/A*: it isn't a real gap. Leave it off the list, and still don't claim it.

Pay is never a gap: what the job pays, or a level that may pay less, is the candidate's decision and nothing their record could meet, so leave it out of this list and out of the words of any gap. When the pay could rule the job out, give it a **Check before applying:** line.

The dashboard reads two kinds of line from the notes and shows them on the job: a `- **Deadline:**` line with the date written out in full (November 8, 2026) when the posting gives one, and one `- **Check before applying:**` line for each thing that could rule the application out or needs a decision first, such as residency, relocation, a clearance or a core requirement the record doesn't meet. Open each with a bold label of two to five words that names the issue, then one sentence, as in `- **Check before applying:** **Oregon residency.** The remote option is open only to Washington residents, so confirm Oregon counts.` Lists on the dashboard show the label alone, so make it name the issue, not just say there is one. An ask for more years of a skill than it has existed, which "How old the skills it asks for are" names when there is one, isn't a requirement the record doesn't meet: nobody does. Note it once under the gaps as an ask nobody could meet, with the candidate's own time on the skill against its age, and leave it off the **Check before applying:** lines.
