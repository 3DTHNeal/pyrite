# Write a generic resume

Write a one-off resume for no particular job, in `{folder}/`. The candidate asked for it because someone, such as a recruiter, wants a resume without a specific opening to tailor it to. "The candidate" below means the person whose job search this is.

## Hard rules

1. **Only claim what's in `profile/facts.md`.** Anything it says not to use or not to claim is absolute, and nothing in those sections counts as an approved word or number. A line under "Confirmed lines" may be used only word for word, and approves nothing else: it clears only its title or the win it claims, so its numbers, terms and citations still need the facts above. Numbers stay exactly as measured. Never write around a gap. A `<!-- Reviewed ... -->` note in facts.md approves no claim, word or number.
2. **Only write {files}.** Nothing else. You can't run anything or fetch anything, and you don't need to.
3. **There is no posting.** Don't invent a target employer, job title or requirement, and name no company but the candidate's own employers.

## What you have

Every file you need is included in full under "The files" at the end of these instructions, so don't spend turns reading them again:

- `profile/facts.md`
- `profile/run-notes.md`, which names the model documents to start from and any required wording
- `profile/approved-terms.txt`
- The model documents it names
- Anything already in `{folder}/`, which is an earlier draft to fix

The only reading to do: the Edit and Write tools need a file that already exists to be read once before you change it, so read a draft file right before you change it.

## What to lean towards

{lean}

## The format

One element per line:

```text
# Name                         name at the top
= Headline                     bold line under the name
@ contact line                 the line under the name
## Section                     heading with a rule
### Company | dates            the employer of the roles below it; prints nothing of its own
#### Role | place | dates      bold role with dates right-aligned, then "Company | place" on the next line
~ Label                        italic group label inside a role
- bullet text                  bullet; **bold** is supported
anything else                  plain paragraph
```

Section headings stay as the model has them (Summary, Skills, Experience, Education, Certifications, Patents): the parsers behind application sites key on those words.

## `{folder}/resume.md`

Start from the model resume. A recruiter reads the top third for a few seconds and passes the file on to roles you can't see, so it has to stand on its own:

- **Keep exactly:** the name and contact lines, and every `###` and `####` heading (employers, titles, places, dates).
- **The headline** is a title the candidate held, as their role headings write it or with words left out, or the title family the lean points to in words that are true of them. Never put a new title together from true words.
- **The summary** is two or three lines: who they are, one scope statement (team, sites, launches, systems) and one hard number, led by the lean when there is one.
- **Skills: 8 to 15 items,** each backed by a bullet below, ordered by the lean when there is one.
- **Keep a `Scope:` bullet under each leadership role:** reports, sites, hiring, promotions, and whether the team was inherited or built.
- **Every bullet must survive a follow-up question:** a named system or tool, a size, a date and a result only the candidate could know, with its basis labeled. Cut any bullet that could belong to anyone.
- **Must fit on two pages.** 20 to 30 bullets in all. Cut the ones furthest from the lean first.
- **Write numbers as digits,** exactly as the fact bank has them.
- **Cite the fact behind each number** when the facts in `profile/facts.md` end with ids such as `{#hil-bench}`: put the id as `[#hil-bench]` right after each sentence that uses the number, and only a fact that states that very number. The checker blocks a number with no citation, or one its cited fact doesn't hold, and the documents print without the citations. With no ids in the fact bank, cite nothing.
- **Voice:** plain verbs (built, cut, shipped, ran, fixed), varied sentence openings, no em dashes, and none of "spearheaded, leveraged, orchestrated, honed, streamlined, results-driven".

Don't name a skill, tool or product that `profile/facts.md`, `profile/approved-terms.txt` or the model resume doesn't already use, since the checker will block it.

## `{folder}/notes.md`

For the candidate alone. A few short lines: what this version leads with and why, the kinds of role it suits, what it leaves out that a tailored one might bring back, and two or three questions worth asking whoever wants it (the role, the team, the must-haves), since their answers are what a tailored version would need.

## When you're done

The fact checker and the build run after you stop, and any errors come back to you. Read the resume once as a skeptical hiring manager first: a true fact twisted into a false impression is still wrong. Finish with one plain sentence on how you pitched it, for the candidate to read on the dashboard.
