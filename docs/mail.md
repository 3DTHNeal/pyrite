# Reply detection

[All of the guide](README.md) · Inside: [How reply detection works](inside-mail.md)

Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`.

`pyrite inbox` runs after each morning board check. It reads the sender, subject and date of recent mail and compares them with every active job you've applied to, and with those marked ghosted, by you or by a board check, since an answer can still come. A match appears as **Possible reply** on the job's card, in the to-do list and on its timeline.

Mail counts from the start of the day you applied, so an answer that came before you pressed **I applied** is found.

A match never changes a status, so a wrong one can't affect the response rate. Read the email, then use the usual buttons if it's real, or **Dismiss** if it isn't. With several on one job, a message that reads as an answer shows before one that doesn't, then the newest, and **Dismiss** settles only the one shown. **Dismiss** is beside each possible reply on To do, on its stage's page and in the job's panel, above the email's text.

Mail from an employer whose offer you accepted is read too, since it may take the offer back or move the start. It shows on the job's panel and the Offer page until 30 days after your start date, or 90 days after you accepted when the terms give none, and on To do until the day you start. It never moves the job, and **Dismiss** is all it offers: if the offer fell through, press **Reopen**. The mail still waits after that. While it waits, **Wrap up** on To do and on the Offer page starts by saying to read it first.

An email that names no job may be about any application at that employer, so it's on each of them. To do lists the email once and names them all, each opening its own job, those you've interviewed for first. Mail marked as a likely response or rejection comes first there, and unmarked mail with a mailing's subject, such as "5 new jobs for you", comes last. **Dismiss for all 3 jobs** settles it on exactly the jobs named. On a job's own page, which names the others, **Dismiss for this job only** settles it there alone. Logging a reply or a rejection settles all the mail waiting on that job, and on that job only, since only you know whether it answers the others too. It says how many jobs it's still listed for, and how many more emails it settled. **Undo**, for ten seconds after a dismissal, lists it again.

There are two ways to read the mailbox. IMAP with an app password is the plain one, and reads the text only of mail that matches an application. The Gmail connector in Claude Code needs no password on disk and also warns about job scams, at the cost of one short Claude run per board check. **Settings** on the dashboard, under **Mail**, picks between them and says whether the last read worked. It sets `source` and `lookback_days` under `[inbox]`, and the IMAP login stays in its own file, which Settings never shows or changes.

## Reading a possible reply

A match's text is read too, the newest 40 at each check with any others left for later checks however old they get, so you can work through the list without opening your mailbox for each one. In the to-do list, **Read its text** opens the start of the email under the line; the job's panel shows it under **Possible reply**. Once you've dealt with one, **Read its text** is under its line in the panel's Activity, and To do's **Set a day**, the job's page and its panel have **Read their email** beside what asks for the day or the next step. Each one is marked with what it looks like:

- **Looks like a rejection**: it says so in the usual words, such as "unfortunately", "we've decided to move forward with other candidates" "we won't be moving forward" or "the position has been filled". The panel offers **Log the rejection**.
- **Looks like a response**: someone wants to talk, schedule, interview, test or make an offer. The panel offers **Log the reply** for a job still marked applied. A ghosted job's panel offers both, whatever the mark. Once an interview is logged, mail is only marked this way when it asks for something or makes an offer, since a rejection after an interview often says so in soft words. The rest gets no mark, and the panel offers both.
- **No mark**: its words don't settle it, so read it. That includes mail in a language other than English, a receipt that comes more than two days from when you applied, or that also asks something of you or says something of your application alone, such as "please upload your license", "your resume file could not be opened" or "you're shortlisted", mail that only thanks you for applying, as most rejections do first, mail with a rejection's words that also asks you to talk, or on a job you have or took an offer from, where "unfortunately we can't move on base" is an answer, "unfortunately" about a call that has to move, mail from a scheduling, testing or signing service, and mail from a shorter web address than the employer's name, such as `tessellate.example` for Tessellate Robotics. Another company may have that address, so it's listed only when it names the employer in full and its subject is about an application you made. Check the address it came from, and list it under `[inbox.domains]` if it's theirs.
- **Receipts** from around the day you applied never reach the list: "we've received your application", "your application is under review", "we will respond only to those whose qualifications best match". Nor do password resets and sign-in codes, whenever they come. A receipt that promises an interview "if your experience matches", gives a number for questions or has an optional survey is still a receipt. Words of a rejection or a response win over a receipt's, so mail that's both is shown rather than left out, and so do words that ask something of you. From one person's address, such as `dana@`, mail is a receipt only when every sentence of it is one: "we got your application" with anything else beside it shows. An answer from a shared address, such as `hr@` or `info@`, that starts like a receipt may still be taken for one, so none is left out in silence (below).

**Mail that's left out is said.** A receipt, password reset or sign-in code gets a line under the job's Activity, **Read as a receipt**, with the sender, subject and date and none of its text. So does mail from before you last updated the job that no check had read, as when you log an interview after a call and the email with the details was already in your mailbox: **Came before you logged this**. Neither is a reply, so nothing counts it, and To do doesn't list it. The check's report says how many it left out: "0 possible replies. Left out: 1 receipt, 1 from before your last update." It also counts shop orders and mailings, which get no line, and over IMAP, mail from an address that only looks like the employer's. Each is counted once.

**Back a stage**, for a move made by mistake, gives back the mail that move settled: it waits on To do again, and what came before the press is found by the next check.

A reply, interview, offer or rejection you log for an email is dated when that email was sent, not when you pressed, and never ahead of now: the email whose **Log the reply** or **Log the rejection** you press, or else the waiting one that reads as what you log. With none, or only mail that reads as neither, such as a newsletter, it's dated now.

The mark comes from plain rules on the subject and text, not from a model, so read the text before you log anything. It leaves the mark off when it can't tell, since a rejection left out or called a response is worse than a receipt you have to dismiss.

Whoever sent an email wrote every word of it, so its text is treated as hostile:

- It's plain text before it's kept. An email's own plain text is read where it has any that says something, and its HTML where it's blank or only says to view the email as HTML or in a browser. HTML is reduced to the words a reader would see: scripts, styles and text hidden with CSS are dropped, and so are zero-width, direction-changing and control characters.
- Every link becomes the name of its site, such as `[link to careers.contoso.com]`. The address itself, with any tracking token in it, never reaches the dashboard, and nothing in the text can be clicked.
- The quoted history under a reply, and unsubscribe footers, are cut. A message a recruiter forwards from a colleague at the same company is read and shown as part of the mail; your own letter sent on isn't. What's left is held to 1,500 characters.
- The dashboard draws it as text only, so markup in an email can't run on the page, and it's never handed to Claude.
- It's kept beside the timeline, not in it, and cleared 30 days after it was read. What the mail looked like stays, and Activity then shows the line alone; the mailbox keeps the original. A scam warning's text goes as soon as you dismiss it.

## Through the Gmail connector

Set `source = "gmail"` under `[inbox]` in `search.toml`. Each board check then starts Claude Code for one narrow job: copy the sender, subject, date and snippet of recent mail, and a little of the text of mail about hiring, into one JSON list that it hands back as its closing message. That run gets only the Gmail `search_threads`, `get_thread` and `get_message` tools, and no tool that writes, so it can't send, reply, label or delete anything, or touch a file on this machine, whatever an email tells it. The Gmail tools that send or change mail are also denied by name, so a workspace `.claude/settings.json` can't allow one. Claude only carries the list; it isn't taken at its word. The sender, subject, date and text come from what Gmail returned in that run, not from Claude's copy, so one email can't have Claude list it as from an employer or put its words under an employer's. The board check's report says how many messages Claude named a sender for that Gmail didn't show, and how many had text that wasn't theirs. A message Claude left out of its list is still recorded, as Gmail gave it, without saying what kind of reply it looks like until a later check has read its text. Gmail's search lists only some messages of a long thread, and the newest may be missing, so where Gmail says a thread has more, the run reads its other messages too, at most 20 threads at each check, and none again until it grows. A thread that couldn't be read fails the check once, so the next one tries again; after that the Sources tab only says so. A run that called any tool besides the three Gmail reading ones, or handed back two lists, isn't used at all. The run is told the companies you've applied to and those under `[inbox.domains]`, never every company a board listed. A run that couldn't read the mail, whether it says so, hands back a list that was cut off, or wraps an empty list in a sentence, counts as a failed check, so the next one reads the same days again. So does one that stopped before the end of Gmail's search results, or that Gmail wouldn't give the text of a possible reply: what it did read still shows. So does a run that started without the Gmail tools: Claude Code is told to wait for its connectors before the first turn, and a start that still finds Gmail not yet connected is tried once more 30 seconds later. A connector that needs signing in again, or isn't set up, is named on the Sources tab rather than retried. The list is thrown away once judged. Only a possible reply or a scam warning keeps the start of its text, made safe as [above](#reading-a-possible-reply). Only the Primary and Updates categories are read, since that's where replies and recruiter mail land, mail from job boards such as LinkedIn and Indeed is left out of the search, since an alert is never a reply, and the text of a message is read only when it's about hiring, or when it comes from an employer or applicant tracking system and names a company you've applied to. A job board's is never read, and Claude may read up to ten messages in one turn. Reading a reply's text costs a little more than the headers alone; a later run reads back only a couple of days, so it stays a few messages. Plain code does the matching above, and the scam check below. The run is counted under **Checking mail** on the [Claude usage](schedule.md#claude-usage) panel. It uses Sonnet, since copying headers needs no judgment; `model` under `[inbox]` picks another. The first read of a week or two of mail is the longest and dearest one, since later runs only read back a couple of days past the last good one.

Setup: connect Gmail under Connectors in the Claude desktop app, press **Sign in to Claude** under **Settings › Claude** if it's there, and approve it with the Claude account your Gmail connector is on. Then test it:

```bash
.venv/Scripts/python.exe tools/pyrite.py inbox
```

**If the Sources tab says Claude is signed out**, press **Sign in to Claude** beside it. Once you've approved it, mail is checked again by itself. [Signing in to Claude](schedule.md#signing-in-to-claude) says more.

**If the Sources tab says the connector needs signing in again**, follow **Open Claude's connectors** there, or in Settings under **Mail**, to <https://claude.ai/settings/connectors>. Gmail can still show as connected after Google has turned its sign-in away, so seeing it connected doesn't mean it works. Disconnect Gmail, connect it again and sign in to Google, then press **Check mail and boards**. A check that failed never counts as a good one, so the next good one reads back to the last that worked, however long ago that was, as far as your oldest open application. **Waiting to hear** says when mail was last read. After a long pause there may be more mail than one check reads: the newest is read first, later checks go on through the rest, and the Sources tab says so.

A Claude session that has read Gmail itself can also hand over an export in the same shape as `tools/pyrite/mail_check.md` describes, with `pyrite inbox --from <file.json>`.

**Scam warnings** appear as **Possible scam** at the top of the to-do list, with a **Possible scam** mark on the card of any job whose company the mail names, and at the top of its panel, whichever tab you're on, with the reasons in plain words. Only mail about hiring, or mail that names a company Pyrite has seen, is looked at. Mail about contract work, a rate by the hour, a coding test or a founder introducing themselves counts as hiring mail, and through Gmail its text is read. An order, a return or a sign-in code that names a company is left alone unless it's about hiring or the job.

One strong sign is enough:

- **An address that isn't the company's.** A domain that looks like the company's but isn't, including one spelled with letters from another alphabet, one that misspells it (`contosso`, `c0ntoso`, `fabrikarn`), one that puts the company's address in front of someone else's domain (`contoso.com.hr-verify.example`), and one that borrows the name of a hiring system or job board (`greenhouse-careers`, `lnkedin`). Once the company's own domains are known, its name at another ending, such as `contoso.top` beside `contoso.com`, is a lookalike too. A company whose postings are on one domain, such as a `.jobs` site, may mail from its plain name at an ordinary ending like `.com` or `.dev`, so that isn't, unless the ending is one anyone registers for a few cents. A display name that shows another address than the sender's counts here too.
- **A personal address claiming to be the company**, or replies routed to a personal address. So does someone signing for a firm ("I run …", "founder @ …", "CEO of …") from a personal address; from the firm's name with a word stuck on, it's a weaker sign.
- **An interview over a chat app**, such as WhatsApp or Telegram, or a link to one.
- **Money:** gift cards, checks, wire transfers, crypto, bank details, fees for training, a background check, certification or a starter kit, being asked to buy equipment, reshipping goods or passing money through your account, an overpayment to send back, and task-scam hooks such as "recharge your account to unlock your earnings".
- **A code sent to your phone**, asked to be passed on, since it opens your accounts.
- **A fake coding test:** a stranger asking you to clone and run a repository or `npm install` a "coding test", to paste a command into a terminal or press Win+R to "fix" a screening page, or to update a camera driver. This is how developer-targeted malware gets installed.

Weaker signs need two together: "you've been selected" wording or flattery such as "based on your LinkedIn", pressure to act within hours, being told to check who they are on LinkedIn rather than a company site, a link shortener, a page on a free host such as `vercel.app` or `netlify.app`, a form to fill in, or a passport, date of birth or travel refund mentioned with no money or chat app beside it. Mail from the company's own domain or a known applicant tracking system gets the benefit of the doubt on wording, because a real offer also mentions deadlines and ID checks; signing for a company never earns it, since anyone can register a domain to match the name they sign with. The rules draw on current FTC, FBI and security research on job scams. A warning changes nothing. Open the mail yourself, don't reply, click, run or pay, and **Dismiss** it if it turns out to be genuine.

**A background check after an offer** can be real, and a real one also asks who you are. So once a job is at Offer or accepted, mail that names that employer and comes from Checkr, First Advantage, GoodHire, HireRight or Sterling, at their own address, is still a warning, but it says "Ask Contoso if they use Checkr before you reply, click or share anything. You never pay for your own background check." in place of "Don't reply, click or pay". Ask the employer by an address or a number you already had. With a chat app, a payment, a fee, a card, a bank, a code, a hidden link or anyone else's address to reply to in it, or from any other address, it warns as ever. The list is `SCREENING` in `tools/pyrite/hosts.py`.

## Through IMAP

**Setup.** Until this is done, the command says it isn't set up and exits cleanly.

1. Create an app password at <https://myaccount.google.com/apppasswords>, which needs 2-Step Verification turned on.
2. Create the credentials file. It lives outside this repository, and the command refuses to use it if other users can read it. On Windows it checks the file's access list, and a file created in your home folder is private by default.

   ```bash
   mkdir -p ~/.config/pyrite && cp tools/pyrite/imap.env.example ~/.config/pyrite/imap.env
   ```

3. Open `~/.config/pyrite/imap.env` and fill in `IMAP_USER` and `IMAP_PASSWORD` yourself.
4. Test it. With no applications logged yet it still checks the login.

   ```bash
   .venv/Scripts/python.exe tools/pyrite.py inbox
   ```

An app password opens the whole mailbox as far as Google is concerned. The read-only behavior comes from this code, which opens folders with `readonly=True`, asks for headers first, and reads the start of a message's text, with `BODY.PEEK` so it isn't marked read, only when the message matches an application. To cut off access, revoke the password on the same Google page.

**What counts as a match:**

- Mail from the company's own domain, including subdomains. An accent in the company's name may be left out of it, or spelled in two letters, as `muller` or `mueller` for Müller, an "&" may be left out or be "and", and the name may have its Inc or Corp where your record of it does: `acmecorp.com` is Acme Corp's, and only looks like Acme's. If an employer uses a domain that doesn't match its name, add it under `[inbox.domains]` in `search.toml`, by any spelling of the employer's name: `"Contoso"` counts for a job at Contoso, Inc.
- Mail from an applicant tracking system such as Greenhouse or Workday, if the company is named as a whole word in the sender name or subject. Mail from `workablemail.com` and `greenhouse-jobs.com`, whose own sites don't name the address it comes from, has no label. One Pyrite doesn't read boards from, such as Paylocity, may name no company: then the mail shows, with no label, on an application posted there when its subject names the title or is about your application.
- Mail from a service employers schedule, test or sign through, such as Calendly, HackerRank or DocuSign, if the sender name or subject names the employer in full and the subject is about an interview, a test or an offer. Anyone can have an account on one, so it has no label. On a mailing list, only a subject about your own application will do. Through Gmail, one whose answers would go to an address that isn't the employer's, a service's or a hiring system's is a scam warning alone when it has two weak signs. One from a signing or scheduling service whose answers go to an address on the employer's own domain, as Pyrite knows it from the posting's link or `[inbox.domains]`, isn't a warning for that alone; any other sign in it still counts. The list is `SERVICES` in `tools/pyrite/hosts.py`.
- Mail from an address under **People** on one of your applications there, however the employer's name is spelled on each, such as an outside recruiter's or a personal address, whatever its domain ([Interviews and the people on a job](applying.md#interviews-and-the-people-on-a-job)). This holds for both IMAP and the Gmail connector.

**What it can miss or get wrong:**

- It misses outside recruiters and personal addresses that aren't under a job's **People**, LinkedIn messages and anything in Spam. Keep reading your email.
- The scam rules work from patterns, so they miss a scam that uses none of the usual tells and can flag a blunt recruiter. They're a prompt to look closer, not a verdict.
- Automatic mail isn't a reply, so it's left out: "thanks for applying" receipts, password resets and sign-in codes, and mail from an employer's shop, such as an order, a delivery or a return. "Your offer package" and "Refund of your travel costs" are about the job, so they aren't an order, and nor is anything from one person's address, from one that hires, such as `hr@` or `careers@`, or with only your job's title to say so, such as "Your delivery driver road test". So is what an employer sends everyone on its list: more jobs for you, a job alert, or "complete your profile", when its text says nothing else and gives no time, date or phone number. When that isn't plain, it's flagged, since an employer may need your profile to go on with your application. Mailing-list mail is skipped unless its subject is about hiring. "Thank you for your interest" is a receipt as often as a rejection, so it's left out only when its text says neither. When the text couldn't be read, it's flagged.
- If you've applied to two roles at one company, a match appears on both, unless its subject names one of their titles. A subject that names another job there, such as one already closed, goes on none of them, and nor does a rejection whose text names one.
- Sender names can be forged. Treat a match as a prompt to open your mailbox. The text the dashboard shows has no links to follow, by design: go to the employer's site yourself.

## Mail that isn't Gmail

IMAP works with any provider that lets a program sign in with a password of its own, which most call an app password. Beside `IMAP_USER` and `IMAP_PASSWORD`, `~/.config/pyrite/imap.env` takes three optional lines:

- `IMAP_HOST`: the provider's IMAP server. It's `imap.gmail.com` when unset.
- `IMAP_PORT`: 993 when unset, which is right almost everywhere. Pyrite only connects over TLS and checks the certificate.
- `IMAP_FOLDER`: the folders to read, separated by commas, such as `INBOX, Archive`. Leave it out and Pyrite chooses: Gmail's All Mail where there is one, or the folder the server marks as all mail under another name; otherwise the inbox and the folder the server marks as the archive, so a reply you read and archived before the morning check still counts. Unless you name them, Spam, Sent and Trash are never read. Mail from your own address is skipped wherever it's found.

**Settings** shows the server and folders in use under **Mail**: the ones `IMAP_FOLDER` names, or else the ones the last check that worked read at that server. It never shows the login.

| Provider | `IMAP_HOST` | Password | Folders |
|---|---|---|---|
| Gmail | unset | An app password, at <https://myaccount.google.com/apppasswords> | All Mail, found by itself |
| iCloud Mail | `imap.mail.me.com` | An app-specific password from your Apple Account's Sign-In and Security page | Inbox and Archive, found by themselves |
| Fastmail | `imap.fastmail.com` | An app password from Settings › Privacy & Security, with IMAP access | Inbox and Archive, found by themselves |
| Yahoo Mail | `imap.mail.yahoo.com` | An app password from Account Security | Inbox and Archive, found by themselves |
| A domain of your own | Ask your host | Often your mail password, or an app password if it offers one | Set `IMAP_FOLDER` if your archive isn't marked |

Only Gmail has been tested against a real mailbox. The others are tested against a stand-in server with their folder names and none of Gmail's extensions, which Pyrite doesn't use. If one works, or doesn't, for you, say so in an issue.

**Where it can't work.** Outlook.com, Hotmail and Live accounts stopped taking passwords from other programs in 2024 and need a Microsoft sign-in that Pyrite doesn't have, so reply detection can't read them yet. The same goes for a work account whose administrator has turned passwords for IMAP off, and for any provider without IMAP. Forwarding a copy of your mail to a Gmail or Fastmail address you set up for this works around it. Without that, mark replies with each job's buttons.

If the login or connection fails, the board check still succeeds and **Email replies** shows as failing on the Sources tab. Once you read mail the other way, the way you left is no longer listed there or counted as failing.
