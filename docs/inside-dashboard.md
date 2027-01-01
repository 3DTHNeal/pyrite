# How the dashboard is built and guarded

[All of the guide](README.md) · [How it works](how-it-works.md)

The dashboard is a small web server on your own computer and one page that talks to it. It holds everything about your search, and the page shows text that strangers wrote, so it's built on the assumption that something will try to misuse it. This page covers how it's put together, which guard stops which attack, how the page gets its data and writes your files, and one save from a click to the disk. [The dashboard](dashboard.md) is the guide to using it, and [Looking after Pyrite](upkeep.md) covers starting, stopping and backups.

## What it's made of

[`server.py`](../tools/pyrite/server.py) is the whole server, built on Python's own `http.server`: `DashboardServer` is a `ThreadingHTTPServer`, so each request gets a thread, and `Handler` has only `do_GET` and `do_POST`. There's no web framework.

| Address | What it serves | Needs the key |
|---|---|---|
| `/` and `/static/...` | `index.html` and the scripts, stylesheets and icons under [`static/`](../tools/pyrite/static/) | No |
| `/api/...` | JSON: the page's state, a job's detail, Settings, Profile, Help, and every change | Yes |
| `/files/...` | A finished document under `applications/` or `archive/` in the workspace | Yes |

The static files are a fixed table, `STATIC_FILES`, built when the module loads and read then too (`STATIC_READ`), so no path in a request names a file to read, and a code folder that changes under a running dashboard can't put a newer page in front of the older Python. A change to a script shows after a restart. A script added to `static/views/`, `static/stages/` or `static/profile/` is served and loaded with no list to add it to, and since the scripts share one scope, a test fails when two declare one name. `resolve_file()` serves a document only when its resolved path is inside `applications/` or `archive/` and its suffix is one of the four in `MIME`, resolving both sides first, since a Windows short name or a `..` can spell one folder two ways. The database, the profile and the code can't be reached.

Quick changes, such as passing on a job, run inside the request through `apply_action()`, whose status button sets only `USER_STATUSES` (applied, passed, ghosted, withdrawn): a draft becomes ready only by passing the assay. Anything long starts a separate process through `claude_code.spawn_worker()`, so restarting the dashboard never stops a run halfway. [`tasks.py`](../tools/pyrite/tasks.py) `begin()` claims a row in `tasks` inside `BEGIN IMMEDIATE`, so a double click can't start two of a kind, and the worker reports its progress there. [Inside a Claude run](inside-claude-runs.md) covers the runs themselves.

## Who it's guarding against

| Threat | Guard |
|---|---|
| Another computer on the network | Listening on `127.0.0.1` only |
| A web page that points its own domain name at your computer (DNS rebinding) | The `Host` check |
| A web page that makes your browser send requests here, with an image, a link or a form | `Sec-Fetch-Site`, `Origin` and JSON-only posts |
| Another program or account on this computer, or a web page a research run was steered to | The dashboard's key |
| A posting, an email or a draft that carries markup or script | Text nodes only, under a strict content security policy |
| Something with the key, or driving your browser, that tries to let drafts say more | The one-time code, and settings the page can't reach |

A post runs through them in this order, and the first that fails answers:

```text
POST /api/...
  1. Host is 127.0.0.1, localhost, [::1] or a name under allowed_hosts   else 403 "bad host"
  2. Sec-Fetch-Site is same-origin or none (or absent)                   else 403 "bad site"
  3. The pyrite_key cookie matches the key                                else 401, and the page says how to get it
  4. Origin, if sent, is this Host                                        else 403 "bad origin"
  5. Content-Type is application/json                                     else 415 "json only"
  6. The body is at most 500,000 bytes and is a JSON object               else 413 or 400
  7. The route
```

A GET runs steps 1 to 3, with 2 and 3 only for `/api/` and `/files/`. `_guarded()` wraps every request so it always gets an answer, since a dropped connection tells the page nothing. An unexpected error sends the page a plain sentence and prints the traceback to the dashboard's window, because an error's text can quote a database query.

## Localhost, and a port of its own

`make_server()` binds to `127.0.0.1`, so nothing on the network can connect. On Windows, Python's `SO_REUSEADDR` would let a second process listen on a port already taken and answer in the dashboard's place, so `DashboardServer` uses `SO_EXCLUSIVEADDRUSE` there instead. [`launch.py`](../tools/pyrite/launch.py) works the other way round: it counts a port as Pyrite's only when its page has `<title>Pyrite</title>`, and only stops a process whose command line is Pyrite's own `serve`, so another program on the port is named and left alone.

## The Host header and DNS rebinding

In a DNS rebinding attack, a page at the attacker's domain changes that domain's address to `127.0.0.1` after it has loaded, so its requests here count as same-origin. The `Host` header still carries the attacker's name. `Handler._host_ok()` strips the port, lower-cases it, and accepts only `ALLOWED_HOSTS` (`127.0.0.1`, `localhost`, `[::1]`) or a name listed under `allowed_hosts` in `[dashboard]`, such as a private network name for your phone. A request with no `Host` is refused. `allowed_hosts()` takes only a list of names, matched exactly; a single string allows nothing, and `pyrite doctor` says so. If `search.toml` can't be read, localhost alone still gets through, so the page can say what's wrong with the file.

## Cross-site requests, and JSON only

Any website can make your browser send a request to `127.0.0.1:8787` with the right `Host`: an `<img>` tag does it. It can't read the answer, but the request alone could start work or open a document. `_site_ok()` reads `Sec-Fetch-Site` and accepts only `same-origin` (the page itself) and `none` (a typed address or a bookmark), refusing `same-site`, which another port on this computer gets. A client that sends no such header isn't a browser, and the key decides for it.

Posts get two more checks, which also cover browsers that don't send that header, such as for a plain-http name under `allowed_hosts`. An `Origin` that isn't this host is refused, and only `application/json` is accepted: a form on another site can post only form encodings or plain text, and sending JSON across sites needs a CORS preflight, which this server never approves since it has no `OPTIONS` handler. A body over the limit is read up to a bound before the 413, because closing on unread bytes resets the connection on Windows and the page would never see why. A connection that stalls is dropped after `Handler.timeout`, 30 seconds.

## The dashboard's key

None of the above stops another program on this computer, which can simply connect to `127.0.0.1`. Issue #231, from an adversarial review, made the point: any local process, another account, or a research run that a web page persuaded to fetch `http://127.0.0.1:8787/api/state` could read and drive the whole search. So everything under `/api/` and `/files/` needs a key.

[`dashkey.py`](../tools/pyrite/dashkey.py) keeps it in `~/.config/pyrite/dashboard-key`: `secrets.token_urlsafe(32)`, written to a temporary file made with mode `0600` and moved into place, so no other account can ever read it. It lives outside the workspace so that no Claude run, which reads only the workspace, can read it, and so one key serves the demo and every workspace. A file holding fewer than `MIN_LENGTH` (40) characters wasn't made here and is replaced.

The launchers and `pyrite open` open the page at `/?key=...` once (`dashkey.link()`). `Handler._take_key()` checks it, sets the `pyrite_key` cookie and redirects to `/`, so the key leaves the address bar. The cookie is `HttpOnly`, so no script on the page can read it, and `SameSite=Strict`, so the browser never sends it with a request another site starts. It lasts 400 days (`KEY_COOKIE_SECONDS`), the most a browser keeps a cookie. Each request compares the cookie with the file using `hmac.compare_digest()`.

The issue proposed a fresh token at each start, as Jupyter does. Pyrite keeps one key in a file instead, so a dashboard restarted after an update still recognises your browser; `pyrite key --new` replaces it. The page at `/` needs no key, so a browser without one still loads it and `showKeyNeeded()` says how to get one. The refusal says whether the server is the demo, which only tells the page which way to the key to name: the demo's own link, which `pyrite demo` printed and opened.

## Building the page from text, under a strict policy

Posting text, email subjects and senders come from the internet, and drafts were written by a model that read postings. If any of it were treated as HTML, a posting could put a script on the page that runs with the key's cookie attached. So `app.js` builds elements with one helper, `h(tag, attrs, ...children)`, which calls `document.createElement` and adds each child as a node or a `document.createTextNode()`, and `fill()` swaps children the same way. Nothing in `static/` uses `innerHTML`. Markdown, in `notes.md` and in Help, goes through `mdInline()` and `markdown()`, which build headings, lists, tables and links as elements around text nodes. Links go through `safeHref()`, which keeps only `http://` and `https://`, so a `javascript:` address becomes plain text.

Every response carries the same headers from `Handler._send()`. The content security policy, `CSP`, is:

```text
default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self';
base-uri 'none'; form-action 'none'; frame-ancestors 'none'
```

It's the second wall in case the first leaks. Scripts and styles load only from the server's own files, with nothing inline, so injected markup couldn't run, and `connect-src` and `img-src` keep even a script that ran from sending your data elsewhere. Styles are set through `el.style`, which the policy doesn't govern, and a test checks that `app.js` never sets a `style` attribute. `Cache-Control: no-store` keeps the search out of the browser's cache, and `Referrer-Policy: no-referrer` keeps a posting's site from learning the dashboard's address when you follow its link.

## How the page gets its data

Almost everything comes from one call, `GET /api/state`, which returns `build_state()` in [`pagestate.py`](../tools/pyrite/pagestate.py): every job with its deadline, signals and history, plus the counts, the stage funnel, the to-do list, the sources, the latest field report and the latest of each run. A closed job you never sent is a short row there (`_short_row()`), with only what Closed, Go to and Companies show and `short` set: jobs are never deleted, so those come to outnumber the rest, and their text is read for the pay comparison alone. `moveNow()` can't draw one anywhere else, so Undo puts back the row the page had before. A job's panel adds `GET /api/job/<id>` for the full posting and timeline, and Settings, Profile and Help have calls of their own. Each open job carries `map`, the towns [`mapped.py`](../tools/pyrite/mapped.py) draws it at, and the state has a `map` of home and the cities round it, so the map on Prospects needs only the outlines of the states, `/static/us-states.json`, which `art/map/build.py` makes. Sized by jobs, which the state's `sized_map` turns on, needs two files of `/static/jobs/` too, the counties as they are and as an industry's jobs stretch them, which `art/map/stretch.py` makes.

The first build after a start takes several seconds, so `SharedState` lets a request that comes while a build is going take that build's answer. The exception is a change: every POST runs inside `STATE.changing()`, and a request after a change began gets a build of its own, so a job you just passed never reappears from a build that started before.

The page asks for state when it loads, every 60 seconds while the tab is visible, and every 5 seconds while a run is going. Three counters in `app.js` (`changesMade`, `stateAsked`, `stateDrawn`) drop an answer older than the one on screen, so a slow answer can't put a job you just moved back where it was. `keepState()` saves each state in `localStorage`, and `showKept()` draws it as the page loads, so a restart shows the last view while the server catches up. The entry is named by workspace (`data-workspace`, which `page()` fills in), and `dropKept()` takes any other out, so one workspace's is never drawn for another. When the key is refused, `emptyPage()` drops it and puts back the page as it was served. A page may keep about 5 million characters there, so `packJobs()` writes each field's name once and not in every job. Each state carries `server`, an id made when the process started (`SERVER_ID`), and `code`, the commit it started on. When an answer comes from a different server, `followRestart()` reloads the page onto the new code, unless you have unsaved edits or a dialog open.

Each answer redraws whole lists and tables, and a browser drops focus onto the page when what had it is replaced. [`focus.js`](../tools/pyrite/static/focus.js) is the one place that puts it back. It notes each control that takes focus, and whenever focus is lost with it, finds the same control in what was drawn, or the job's card where it moved, or the next one like it, or the nearest heading. What closes gives focus back by the same rules. Code that wants focus somewhere, such as on a verdict, puts it there itself, and `focusLost()` says whether focus is anywhere you chose.

## How the to-do list is worked out

The to-do list is worked out inside `build_state()` on every build and never stored, so it can't drift from the jobs it describes. It joins `_setup_orders()` and `_nothing_kept_order()` for what a new workspace still needs; `_judge_order()`, one **Judge** item counting the postings a Claude run would judge (`pipeline.worth_judging()`) while none is going or waiting; `_orders()`, the job items; then `_gaps_order()`, `worksearch.reminders()` (nothing while Work search is off, `worksearch.on()`), `interviews.orders()`, and `_round_orders()` for the interview rounds and the next step of each job that heard back. It then sorts them all by rank, keeping each tier's own order.

Each item's rank is one of the tiers `store.py` names, most urgent first: `TODO_URGENT` (a possible scam or reply, **Act now**, an interview round today), `TODO_CLOSING` (anything closing within `SOON`, 2 days), `TODO_SEND` (**Send** and **Check again**), `TODO_ROUND` (**Upcoming**, **How it went**, **Set a day**), `TODO_BLOCKED` (**Blocked**, and **Closing soon** further off), `TODO_JUDGE` (**Judge**, **Your call**), `TODO_SETUP`, `TODO_DUE` (**Follow up**, **Work search**, **Wrap up**), `TODO_FIX` (**Posting down**, **Draft closed**, **Rework**, **Runs back on**) and `TODO_LATER` (the rest). A **Judge** item whose run can't start yet takes `TODO_SETUP`, after the setup items that say why. Scam warnings and possible replies are checked for every job. After those, each job meets one chain of checks, **Act now**, a possible reply, **Posting down**, **Gone quiet**, **Follow up**, **Reach out**, **Blocked**, and lands in the first that fits, so an application that has gone quiet isn't also due a follow-up, and one with mail that may be its reply isn't chased (#536). `_chase()` says which of the middle four an application needs, once, as the job's `chase`, and Waiting to hear, the cards and the header's count read that too: with a round ahead (`interviews.standing()`) it's none of them, and a next step of your own that's due then is **Act now** (#894, #810). A next step that a round set (`interviews.round_steps()`) makes neither **Act now** nor **Follow up**: `interviews.round_orders()` gives each round in the coming 7 days its own item instead, **Upcoming**, or **Act now** on its day until its time, and **How it went** once it's over, by the same clock the work search record counts interviews by (#535, #528). An offer's answer-by day has an item of its own too, from its terms (`offers.answer_orders()`), so an offer with a round booked has two. Then comes a **Send** item for every draft ready to send, in `pipeline.send_order()`, the order the field report picks its "send first" by, the first tagged `first` when there's more than one, leaving out a draft whose refresh is still running until its new verdict is in, five **Closing soon**, every **Your call** and three **New listing**, each skipping jobs already listed and jobs a dealbreaker holds. `_inbox()` groups the items by kind under one shared sentence from `INBOX_CAUSES`, and gives **Send** an `open_up_to` of `SEND_LISTED` (five), so it starts open with up to five where other groups of more than three start folded. [The to-do list](dashboard.md#the-to-do-list) says what each item means, and [How a job is tracked](inside-tracking.md) covers the statuses and dates they read.

## Writing settings and profile files

The dashboard writes the profile files a resume is checked against, and `search.toml`, which you also edit by hand. Three rules hold for every profile write:

- **The files are fixed by name.** [`profile.py`](../tools/pyrite/profile.py) `FILES` lists the six the Profile tab may write, and a request names a key, never a path.
- **A write names the version it was based on.** The page sends a hash of each file's text as it read it, and the server refuses with 409 if the file has changed since, such as in another tab or your editor. The write happens under one lock, `settings._lock`, which every writer of these files takes.
- **The text from before is kept.** `profile._keep()` copies the old text into `data/history/<key>/` and adds a line to `data/history/log.jsonl` saying why, keeping 50 copies of each file (`HISTORY_KEEP`). History's **Put back** sends that copy through the same save path, so putting back a copy that loosens a check still needs a code.

Each file is written by `util.write_atomic()`: a temporary file beside the real one, then `os.replace()`, so a reader never sees half a file. `profile.write()` writes several files together, and if one fails it puts back those already written. Each is read by `util.read_edited()`, which keeps its line endings, so a save on Windows doesn't rewrite every line, and reads a line ended twice, `\r\r\n`, as ended once, as a run does.

[`tomledit.py`](../tools/pyrite/tomledit.py) changes one setting without losing your comments, which writing the whole file out again would drop. `scan()` finds the exact span of each header and value, and `set_value()` swaps only that span; a key not set yet replaces a commented-out example of itself, such as `# model = "opus"`. Then `_checked()` proves the new text reads as the old one with only that change made, or raises `EditError` and writes nothing.

[`options.py`](../tools/pyrite/options.py) `save()`, behind the Settings menu, changes only keys in its `FIELDS` through `tomledit`, and refuses outright any result `confirm.loosening()` or `confirm.file_only()` objects to. [`settings.py`](../tools/pyrite/settings.py) `save()`, for Cities and industries, swaps in a new `[promote]` block of its own and refuses the save if anything outside it would read differently. `[guard]`, the filters, the port and `allowed_hosts` are in neither, so a browser that holds the key can't change them.

**Put back** beside a database backup posts to `/api/profile/restore`, which calls [`backup.py`](../tools/pyrite/backup.py) `restore()` with a copy's name only, then restarts the dashboard so nothing worked out from the old database stays on the page.

## Confirmation codes for loosening changes

The key says a request came from a browser you gave it to, not that a person at this computer chose the change. So a change that lets drafts say more, such as approving a term, taking a name off "Do not use", trusting another source or confirming a draft's line as honest, waits for a six-digit code that [`confirm.py`](../tools/pyrite/confirm.py) sends to this computer's notifications, naming the change. Tightening a check never needs one. The server decides what counts as loosening, by comparing each file before and after in `loosening()` and `unblocked()`, so the page can't talk its way out of it. [Loosening takes a person](inside-fact-check.md#loosening-takes-a-person) covers what counts.

`require()` runs inside every profile save, after the checks that would refuse it anyway, so a save that can't go through never costs a notification. `_issue()` makes the code with `secrets.randbelow()` and binds it to a fingerprint of the exact change, each file's based-on version and a hash of its new text, so a code sent for one change can't approve another. The server compares against a salted hash it holds in memory; the code itself goes only into the notification and `data/confirm-code.json`, which only your account can read. A code lasts 120 seconds (`LIFETIME_SECONDS`) and allows 5 wrong tries, and no more than 10 go out in 10 minutes, since each is a notification.

[`notify.py`](../tools/pyrite/notify.py) passes the text in environment variables on Windows and macOS, which only your account can read, and the code is in the title. On Linux `notify-send` takes it as arguments, which any account can list, so `notify.private()` is false there and the notification only says a code is waiting; `pyrite code` shows it from `data/confirm-code.json`. A workspace still being set up needs no code, since nothing in it is yours to loosen yet, until an application has been sent (`confirm.asks()`). `allowed_hosts` can't be changed from the dashboard at all (`FILE_ONLY`).

The code isn't a password: anyone who can see the screen can read it. It stops a change made from somewhere else, or by something driving the browser, without the person at this computer seeing it named.

## Worked example: approving a term

Say Alex Rivera's draft for Globex Automation's Staff Firmware Engineer role was blocked because it says "Yocto", which isn't in any of Alex's sources. Alex has used Yocto and wants to approve it, in Alex's own workspace (the demo refuses every save).

1. **The list.** Profile › **Blocked words** shows "Yocto". [`blocked.py`](../tools/pyrite/blocked.py) built that row from the `terms_blocked` events the assay logged on each job's timeline.
2. **The click.** Alex chooses **It's true of me**. [`profile/blocked.js`](../tools/pyrite/static/profile/blocked.js) adds the term to its form, and `profileDrafter()` posts `/api/profile/draft` with the edits and the versions the page read. `steps.draft()` refuses a stale page, then runs `_approve()` in [`sections/blocked.py`](../tools/pyrite/sections/blocked.py), which accepts only a term the list holds and appends it to the text of `approved-terms.txt`. Nothing is written yet. The answer carries the new text, a diff, and `confirm.summary()`'s phrase, "approve “Yocto” for every draft".
3. **Save.** `profileSave()` posts `/api/profile` with `changes: {terms: <new text>}`, `based_on` and the step, through the guards above.
4. **The refusal that asks for a code.** `_save_profile()` calls `_write_profile()`. `profile._clean()` checks the key, refuses control characters and anything over 200 KB, and `refuse_stale()` compares versions. `confirm.require()` finds a loosening, issues a code, writes `data/confirm-code.json`, sends the notification, titled "Pyrite code: 481 207" on Windows or a Mac, and raises `CodeNeeded`. The server answers 428 with the request id and the list of changes.
5. **The prompt.** `api()` in `app.js` throws with status 428, and `profileSave()` opens `codePrompt()` under the form: "It will approve “Yocto” for every draft." Alex types the six digits and chooses **Confirm**.
6. **The second post.** The same body goes again with `request_id` and `code`, and every check runs again. `require()` finds the waiting code, checks it hasn't expired, recomputes the fingerprint from this body, compares the code in constant time, and clears it.
7. **To disk.** `profile.write()` takes `settings._lock`, checks the file's version once more, copies the old text to `data/history/terms/` with the reason "Blocked words: 1 change", and writes the new text atomically.
8. **Back on the page.** The answer is the Profile tab's new view, with new versions, and the page says "Saved. The files as they were before are in History." At the next check of the Globex draft, the assay reads "Yocto" from `approved-terms.txt` and lets it through, and the term leaves Blocked words because a source now holds it.

## Notifications

Besides codes, [`notices.py`](../tools/pyrite/notices.py) tells you what the board check and the daily run found while the dashboard was closed: a run that finished or failed, mail that looks like a reply or a scam, and jobs you're working on that close within two days. Each is off unless you set `notify_run`, `notify_mail` or `notify_closing` under `[dashboard]`. Each says how many and never which employer or why, so nothing about your search shows on a lock screen, and each is wrapped in `_quietly()`, so a failed notification never fails the run it reports on.

On Windows a toast stays on screen until it's closed, so [`notify.py`](../tools/pyrite/notify.py) keeps them from piling up. Each alert from `send()` comes with one line that says it. `_collect()` asks Windows whether the last alert is still there, which means nobody has closed it, and if so shows one in its place with the lines of both, newest first. An older line goes when the new alert is about the same thing, so "Disk: back to normal." takes the place of "Disk space is low." Windows says only that it's there: what it held is noted in a small database in the computer's temporary folder, whose lock also keeps an alert from the dashboard and one from a run from passing each other. When the note or Windows' list can't be read, the new alert is shown by itself and the old one is left. The old toast is always removed before the new one is shown, because Windows makes no popup for a tag that's still in use.

`send_code()` keeps codes in a group of their own, one at a time, and `confirm._clear()` has `remove_code()` take a code away once it's used, cancelled or out of tries, and when it expires. No toast is given an expiry time of its own: Windows then drops it from its list but leaves it on screen, where Pyrite can't reach it.

`PYRITE_NO_NOTIFICATIONS`, set to anything, stops every notification. The tests set it, so a run that a test makes fail is never announced on a real screen.

## Help

Help serves this guide from the code folder the dashboard runs from, so it matches the code that's running and needs no network. [`guide.py`](../tools/pyrite/guide.py) `page()` opens a page only when its name matches `NAME` (lower-case letters, digits and hyphens, or `README`) and is one the folder lists, so nothing else, such as a device name Windows reserves like `CON`, is ever opened. The page draws it with the same text-node renderer as notes, which has no diagram support, so the guide's diagrams are plain text.

## Updates

[`update.py`](../tools/pyrite/update.py) treats GitHub's `main`, as `origin/main` after a fetch, as the latest, and fetches at most once an hour (`CHECK_EVERY`). `why_not()` turns each reason an update can't be done safely, such as edits of your own to tracked files, into a sentence with the git commands to run instead. `why_cant()` refuses a copy with no git, a downloaded copy, or one whose remote is `http://` or `git://`, since anyone on the network could hand over code of their own and the update would run it.

[`inuse.py`](../tools/pyrite/inuse.py) `going()` is the one answer to what is using the code and the database now, for an update, an automatic one, a restart, Put back and a rescore (#794): the runs in `tasks`, one that waits its turn, a rewrite or a check that has a draft, each run on one job, the web research, and a Claude call a request waits for (`claude_code.calls()`). `server._nothing_going()` asks it, gives a save under way `SETTLE_SECONDS`, starts no Claude run or worker meanwhile, and asks again just before the change. A check of the ready drafts that Pyrite started by itself is stopped instead (`tasks.recheck_aside()`), within `ASIDE_SECONDS`. When the dashboard stops, `claude_code.end_calls()` ends any Claude it had going.

`apply()` tries the new code before it moves anything (#795). `_unpacked()` takes the fetched commit out with `git archive`, and `_try()` copies the database into `data/update-trial-…/`, a workspace of its own, and runs the new code's `pyrite trial <jobs>` on it with a limit of `TRIAL_SECONDS`. [`trial.py`](../tools/pyrite/trial.py) is that command: it opens the database, which brings it up to date, checks it's whole and holds as many jobs, and starts a dashboard on a free port to see its page answer. The copy being updated runs its own, older `update.py`, so how the command is started and answers is a promise to every copy out there. The top of `trial.py` lists it: what it checks can change, and that can't. Packages the new code asks for go into a folder beside it for the try, and only then into the Python running Pyrite.

`apply()` only moves forward, with `git merge --ff-only`, to the commit it tried. [`halfway.py`](../tools/pyrite/halfway.py) has `_move()` put the code back when git can't finish. It leaves a marker in `.git/pyrite-update/` before git starts, with a copy of itself, so when the whole computer goes off partway, `tools/pyrite.py` runs that copy before it imports a package that may be half new. The code goes to whichever commit `HEAD` is at, since git moves that last. A file is only written or deleted when it holds the other commit's bytes, or the beginning of either's. The packages go first. When they can't be installed, the new code is tried without them, and the update goes on if that works. Nothing holds the dashboard while the code is tried: `server._code_moves()` is entered just for the move, and the folder is read again inside it. `POST /api/update` refuses while a board check, Claude run or tailoring batch is going, since they run the code being replaced. Then `restart_soon()` stops the server from another thread, `serve()` starts a new dashboard on the new code, and the page polls `/api/alive` until the server id changes, then reloads. With `auto_update = true`, `_auto_updates()` does the same on its own when the button could; `check_updates = false` turns all of it off. [Updating Pyrite](dashboard.md#updating-pyrite) has the rest.

## Colours and icons

Every colour the page uses for meaning comes from the variables at the top of [`style.css`](../tools/pyrite/static/style.css), such as `--good`, `--warn` and `--bad`, each with a light value and a dark one, taken from the icons' palette in `art/icons/palette.py`. The icons are drawn by `art/icons/build.py`, which writes `tools/pyrite/static/icons/`, and a test checks every icon the page asks for is served.

The [new look](dashboard.md#new-look) is a preview, off by default, in two files: [`look.js`](../tools/pyrite/static/look.js), which reads this browser's choice in the page's head and sets `data-look` before anything draws, and [`look.css`](../tools/pyrite/static/look.css), where every rule waits for it. With it on, the pages draw as they always do and `look.js` then moves what they drew, so a control is never written twice. `test_look.py` holds it to that: off, none of it is in the page, and on, every control on every page of the three is still there.
