# Your first week

[All of the guide](README.md) · Inside: [How applications are tracked](inside-tracking.md)

[Setting up](setup.md) ends at **Setup done**, and [Scheduling and Claude runs](schedule.md) begins once the runs start by themselves. This page is what's in between: from the first board check to the first application you send.

## The first board check

**Setup done** offers **Check the boards now**, and the status line at the top has the same button as **Check boards now**. It reads the job board of every company under **Companies to watch**, keeps the postings whose title, place and score fit what you set up, and drops the rest. Reading the boards uses no AI, and takes a minute or so.

The status line then says how many postings it read, how many were new, and how many your filters left out and why, such as *1,100 by title and 60 by location*. When it keeps none, To do says so, and **Roles you want** and **Where you'll work** show what a change would let in. When no board could be read at all, as with no connection or a board's address mistyped, To do says that instead, with **Open Sources** for what went wrong with each. When you watch no board, To do has **Add a posting** for the ones you find yourself. [Finding and ranking postings](prospects.md) has the details.

## What Prospects shows

**Prospects** lists what the check kept, best first, in groups by place: in your area, those that would mean a move, remote, and those whose place isn't clear. **Map** shows where they are. Each row has the company, the title, where it is, its score and the signals worth a look, such as a repost or pay that's missing. Click one to read the posting in its panel, with why it scored what it did.

On each row, **Tailor** asks for a resume for it, ahead of anything else, and **Pass** takes it off the list. With a panel open, **T** and **P** do the same, and **J** and **K** move through the list. [Going through prospects](prospects.md#going-through-prospects) says more.

## Run Claude now

The morning run judges new prospects and writes drafts for the best of them, once [the schedule](schedule.md#the-schedule) is set. To see one now, press **Run Claude now** beside **Judge** on To do, which counts the postings waiting to be judged, or in the status line. It judges the postings you haven't, then tailors a resume, and a cover letter unless you've turned them off, for the jobs you picked with **Tailor** first and then the best scoring. Each draft goes through the assay before it's kept. A run takes a few minutes for each draft, and uses your Claude plan.

**Being tailored**, under Pipeline, lists the jobs in line in the order a run writes them, and why any is held back, such as one of your dealbreakers. A stretch fit or a low score goes after the rest. **Skills you'd like to use**, in Roles you want, raises the score of the jobs that name them.

## Reading a draft

A draft that passes the assay shows under **Ready to send**, and on To do. Open it to read the resume and letter, with the assay's verdict and any warnings, such as a role left out, and the documents to upload. Read every line: the assay can't tell a true fact twisted into a false impression.

A draft the assay blocked stays under **Being tailored**, marked **Blocked**, with what blocked it, and the next run tries again, unless you edited it by hand: then it's yours to finish, and the run leaves it alone. When it keeps failing on something true, the fix is in your facts, not in the check: add it under **Achievements**. [The assay](assay.md) says what it blocks.

## I applied

Send the application yourself, on the employer's site. Pyrite never applies for you. Then press **I applied** on the job. It keeps a copy of exactly what you sent, moves the job to **Waiting to hear**, and reminds you to follow up a week later. [After you apply](applying.md#after-you-apply) says what happens next.

## By the end of the week

Three things make Pyrite run by itself, and **Setup done** lists them with a button to each: the morning runs on a [schedule](schedule.md), [reply detection](mail.md) so a reply shows on To do for you to log, and a backup under **Workspace and backup**. With those set, the next draft arrives the next morning without being asked for.
