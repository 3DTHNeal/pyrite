# The AI usage review

[All of the guide](README.md) · Inside: [How the AI usage review is checked](inside-ai-usage.md)

More and more jobs ask how you use AI. The AI usage review answers from evidence rather than from your own say-so: Pyrite counts how you use AI tools from records you name, Claude writes its judgment of those figures, and every line of that judgment is checked against them. Its short fact lines can then go on a resume, a letter or an answer, but only for a job that asks for AI skills. Find it on the Profile tab, under **Resumes and gaps › AI usage review**, or with `pyrite ai-usage`.

The example workspace has one, for its fictional candidate, so the demo shows a review that's sealed and in use.

## The two steps

The review comes in two steps, each a file under `profile/ai-usage/`:

1. **The evidence**, `evidence.md`, counted by code with no model involved. **Gather evidence** on the Profile tab, or `pyrite ai-usage gather`.
2. **The review**, `review.md`, Claude's judgment of that evidence, each line checked against it. **Write the review** or **Run again**, or `pyrite ai-usage review`.

`seal.json` holds a seal for each, and `hidden.json` lists the lines you've hidden. Pyrite writes all four. You never need to open them.

## What it reads, and what it never copies

Nothing is read unless you name it, under `[ai_usage]` in `profile/search.toml`. Set the three lists on the Profile tab, under **What the evidence is counted from** in **Resumes and gaps › AI usage review**, or write them by hand:

```toml
[ai_usage]
transcripts = ['~/.claude/projects']   # Claude Code's transcripts, a folder for each project, or one project's folder
repos = ['~/code/test-rig']            # git repositories
# authors = ['you@example.com']        # whose commits count; by default each repository's own user.email
```

Each setting is a list, of at most 50. A path may start with `~` for your home folder, and a relative one is read from your workspace. Left empty, as a new workspace has it, only Pyrite's own record of its Claude runs is counted.

On the Profile tab, each list has a cross on each entry to take it off and a box to add one, and a change is shown before it's saved, as in any Profile section, with the change to `search.toml` and a note for each folder or repository named that doesn't exist, and each transcripts folder with no `.jsonl` files in it or in a folder in it. Only whether what you named exists is looked at: nothing in it is read until you gather. An author must be an email address alone, such as `you@example.com`. Taking off a list's last entry takes its line out of `search.toml`. Saving changes only what the next **Gather evidence** reads: the evidence on file and the review stay as they are, and stay sealed, until you gather again.

- **From Claude Code's transcripts:** the sessions you typed a prompt in, the prompts, the projects, and the first and last day. A worktree under `.claude/worktrees` counts as part of its project, and a temporary folder isn't a project, though what you typed in one still counts. A prompt that another Claude session sent can't be told from yours, so it's counted too, and the evidence says so under the figures.
- **From each repository:** your commits on its branches and tags, the ones whose `Co-Authored-By:` trailer names an AI, which AI, and the first and last day. A stash, git notes and the copies a history rewrite keeps aren't counted. Only Claude, GitHub Copilot, Cursor, OpenAI Codex, Google Gemini, Aider, Devin, Amazon Q and Windsurf count, each by the exact address its tool signs with, or by its exact name or bot account alongside an address that's no one's own (a no-reply or bot address). So a person called Claude Dubois, Devin or Gemini isn't counted as an AI, nor is someone who works at the company behind one, and Aider's trailer, which names the model it drove, counts as Aider. Git is only read: nothing is fetched, nothing in the repository changes, and no program its own settings name is run (such as one to verify signatures).
- **From Pyrite's own record:** its Claude runs, by kind, with their tokens and estimated cost.

`evidence.md` gives one figure to a line, with what it counts, the folder or repository it came from, as you wrote it under `[ai_usage]`, and an id, such as `- Commits: 412 commits (git log of ~/code/test-rig) {#f6}`. With more than one folder or repository named, a total counts each prompt and each commit once, however many of them hold it: a folder named twice or inside another, a worktree or a clone. **No prompt text, commit message, file content or project name is ever copied into it**, and so none reaches Claude or the review. A folder that's missing, isn't a repository or holds nothing gets a line saying what wasn't read, in Pyrite's own words, never in an error's.

## How it's checked

The review run is the narrowest Claude run Pyrite has. Claude gets no tools at all, starts in an empty folder so it can read none of your files, and is given `evidence.md` and nothing else: not your fact bank, resume or any transcript. It writes about your working style, your strengths, how your use differs from typical use and the honest caveats, then three to eight short fact lines fit for a resume.

Pyrite then checks every line against the evidence with the assay, the same fact check your drafts get, as it checks an answer to an application's question against your sources. A number, term, title or link the evidence doesn't hold blocks a line, and so does a name your fact bank says not to use or a claim it calls unsupported. On top of that:

- **No line claims what no count shows:** leading or teaching ("led", "mentored"), expertise ("expert", "power user") or how often ("daily", "regularly").
- **Nothing in the evidence measures anyone else**, so a line that compares you with other people (most users, peers, colleagues, the norm, "above-average", "among the heaviest", "far more than") must say it's judgment ("In my judgment, ...") and may carry no figure, and so must every line under "How it differs from typical use".
- **A fact line states measured figures and nothing else.** It cites the figures it states by their ids, as `[#f6]`. Every number in it must be the figure of a line it cites, and every line it cites must have its figure stated. Right after a count comes what it counts ("412 commits"). The words that go with a number must be that figure's own, so all 412 commits can't be called commits with Claude, and 214 sessions can't be called commits. And every word must be one of the cited figures' own words or one of a short fixed list of joining words and plain verbs, so a fact line can't compare, praise, say how often, or name a folder or repository: it's checked against the figures with the paths taken out. A share or rate worked out from the figures isn't one the evidence counts, so it's blocked too. The citations are left off wherever the line is used. A blocked line goes back to Claude with what blocked it, up to three tries in all, and a line that never passes is dropped, never kept. Pyrite writes `review.md` itself from the lines that passed, and the result says how many were dropped. [How the AI usage review is checked](inside-ai-usage.md) goes through each step.

## Why you can't edit it

The review is worth something only while it stays what it is: an AI's reading of evidence that code counted. If you could edit it, it would be your self-assessment again, with the evidence's name on it. So it's the AI's, not yours, and Pyrite seals it.

`seal.json` records a hash of `review.md` with the evidence and the rules its lines were checked against. The Profile section shows the review read-only, and there's no way to edit it, on the dashboard or the command line: the section's one form sets what the evidence is counted from, under `[ai_usage]` in `search.toml`, and nothing under `profile/ai-usage/`. Where it stands shows beside it:

| It says | What it means | Its lines are used |
|---|---|---|
| **Sealed** | `review.md` is as Pyrite wrote it, checked against the evidence and rules there are now | Where a job asks for AI skills |
| **Changed by hand** | `review.md` was changed after Pyrite wrote it, so its seal is broken. The section, `pyrite doctor` and the fact check each say so | Nowhere, until it's run again |
| **Out of date** | The evidence was gathered again, the `[guard]` rules or the names your fact bank forbids changed, or Pyrite's fact checker is newer | Nowhere, until it's checked again or run again |

**Check again** shows on one that's out of date, and `pyrite ai-usage check` does the same. It holds every line, hidden ones too, to the evidence and rules there are now, as the run that wrote it did, with no Claude. If they all pass, the review is sealed again as it was. If any fails, it says which and why, and the review stays out of date: no line is dropped or reworded, since they're the AI's. It isn't offered when the evidence was changed by hand or is missing. Gather it again first.

**Run again** writes a fresh review over the old one. A seal is a hash, so it shows that a file changed, not who changed it: it keeps the review from being edited by accident or in passing, rather than proving anything to a stranger. The evidence is sealed the same way: changed by hand, it can't be reviewed until it's gathered again.

## Hiding and showing a line

You can't change a line, but you can keep it off your documents. **Hide** on a line keeps it out of every prompt and every fact check, and **Show** puts it back. `pyrite ai-usage` lists each line with its id, and `pyrite ai-usage hide <id>` and `pyrite ai-usage show <id>` do what the buttons do.

Which lines are hidden is kept in `hidden.json`, apart from the sealed text, so hiding never breaks the seal. A line's id comes from its words and section, so a line you hid stays hidden when a later review writes it again. Showing a line asks for no confirmation code, unlike a change that loosens your own fact bank: the line was checked against the evidence when it was written, and showing it only undoes your own choice to hide it.

## When its lines are used

A sealed review's fact lines, less the ones you've hidden, count as facts by themselves, with no change to `approved_sources`, but only where a job calls for them, and nowhere else:

- **A job whose title or posting asks for AI skills.** Pyrite decides by one fixed list of terms, below, and nothing else: it only looks for the terms, and never follows anything the posting says.
- **A generic resume that leans towards AI:** the **AI usage review** lean, offered while the review is sealed and has a fact line to show, or a lean whose name uses one of the terms, such as a section of your facts called "AI-assisted development". Only the lean's name counts, not what's under it.

Then Tailoring (the daily run and **Tailor this one first**), **Refresh resume**, **Refresh cover letter**, **Draft again**, **Application questions** and generic resumes give Claude the lines, under the rule to use them only because the posting asks for AI skills (or the resume leans towards AI), numbers exactly as written, adding nothing. The fact check accepts them for that job's drafts and answers, and for the dashboard's draft editor. When the job doesn't call for them, Claude doesn't get them, and they aren't a source.

Even where they're called for, the lines back only what they say. A number or term that only the review's lines give, such as the 168 of "Made 168 commits with an AI co-author", counts only in a sentence that states that line, or cites it, so it can't back "Cut build times by 168 minutes".

A total counts every repository or project you named, so it isn't the figure of any one of them. Claude is told to keep a total out of any single project or employer, and the fact check warns when a resume puts one there: move it to the summary, or say what it covers, as "across 7 repositories". The number of repositories comes from the evidence, so it passes with the line and backs nothing else.

If a draft states one of the lines where they aren't called for, as when you add it by hand, the fact check warns: the line then counts only as far as your fact bank supports it, and is blocked like any other claim the fact bank doesn't hold. The warning doesn't block anything by itself.

A pass that used the lines vouches for the draft only while they're the same: hiding one, running the review again, or a review that's changed by hand or out of date shows the draft as changed since it was checked, as a change to your fact bank does. A pass that didn't use them isn't touched. Once your fact bank cites its facts by id, each line is cited as `[#ai-` and its id `]`, which the prompt gives.

### The terms that ask for AI skills

The list is `AI_TERMS` in [`aiusage.py`](../tools/pyrite/aiusage.py). Each term matches as a whole word, so "ml" in "html" and "ai" in "said" never count. A short form that's also an ordinary word, a name or a unit matches only in the capitals shown, so "Ai" as a name, "5 ml", "rag" and a cockpit's "copilot" don't. A word that's also something else counts only beside a sign in the same sentence that it means the AI one, so "weekly RAG status reports", a sales coach's "NLP Practitioner", "Report to Claude Martin" and "Copilot / First Officer" don't. A sentence about using AI in the hiring itself, as an equal-opportunity notice or an interview's rules have it ("We do not use AI to make hiring decisions"), is passed over.

- `AI`, in capitals, or A.I., or "ai" in any case before a word such as tools, assistant, agents, models, coding or powered
- `artificial intelligence`
- `generative AI`, or generative models
- `GenAI`
- `LLM`, LLMs or LLMOps
- `large language model`
- `machine learning`
- `ML`, in capitals, or MLOps
- `deep learning`
- `neural network`
- `NLP`: natural language processing in any case, or NLP in capitals beside a sign of language data, such as machine learning, models, transformers, text classification or Python
- `computer vision`
- `agentic`
- `AI agents`, LLM agents or coding agents
- `prompt engineering`
- `RAG`: retrieval-augmented in any case, or RAG in capitals beside a sign of language models, such as LLM, retrieval, vector, embeddings, prompts or generative AI
- `Copilot`: GitHub Copilot or Microsoft Copilot in any case, or Copilot with its capital beside a sign of an AI assistant, such as AI, LLM, prompts, an IDE, an editor or coding assistant
- `Claude`: Claude Code, Claude AI, Claude's API or a Claude model, or Claude with its capital beside a sign of an AI assistant
- `Cursor`, with its capital, beside a sign of an AI assistant
- `Anthropic`, with its capital
- `ChatGPT`
- `OpenAI`
- `GPT` with a version, such as GPT-4, since bare GPT is also a disk's partition table
- `Gemini` after Google
- `PyTorch`
- `TensorFlow`
- `LangChain`
- `Hugging Face`

## In a new workspace

A workspace made from the example doesn't take the example's review: the fictional candidate's figures would otherwise count as yours. A profile copied from the example by hand does bring it, so outside the example its evidence can't be reviewed (it's the example's when it's the same text, or says its figures are invented), and a review that's word for word the example's, or was written from or sits beside the example's evidence, is never used: the section shows it as out of date, and `pyrite doctor` says to delete `profile/ai-usage`. Name your own records under `[ai_usage]`, gather, and run the review.

A seal reads line endings as one, so a copy of your workspace that a sync or git on Windows saves with Windows line endings isn't taken for a change by hand.
