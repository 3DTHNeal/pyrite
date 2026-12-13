# How the dashboard is built and guarded

[All of the guide](README.md) · [How it works](how-it-works.md)

The dashboard is a small web server on your own computer and one page that talks to it. Through it you read your whole search, move jobs along, change the files that decide what a resume may claim, start runs and update Pyrite. It holds everything about your search, and the page shows text that strangers wrote, so it is built on the assumption that something will try to misuse it. This page explains how the server and the page are put together, which guard stops which kind of attack and why, how the page gets its data and writes your files, and follows one save from your click to the disk. [The dashboard](dashboard.md) is the guide to using it, and [Looking after Pyrite](upkeep.md) covers starting, stopping and backups.

## What it's made of

[`server.py`](../tools/pyrite/server.py) is the whole server. It uses Python's own `http.server`: `DashboardServer` is a `ThreadingHTTPServer`, so each request gets a thread, and `Handler` is a `BaseHTTPRequestHandler` with only `do_GET` and `do_POST`. There is no web framework and no package to install for it.

It answers three kinds of address:

| Address | What it serves | Needs the key |
|---|---|---|
| `/` and `/static/...` | `index.html` and the files under [`static/`](../tools/pyrite/static/): `app.js`, `profile.js` and a script for each Profile section, `stages.js` and a script and stylesheet for each stage page, `style.css` and the icons | No |
| `/api/...` | JSON: the page's state, a job's detail, Settings, Profile, Help, and every change | Yes |
| `/files/...` | A finished document under `applications/` or `archive/` in the workspace | Yes |

The static files are a fixed table, `STATIC_FILES`, built when the module loads, so no path from a request names a file to read there. `page()` fills in `index.html` with a script tag for every file in `static/profile/` and `static/stages/`. `resolve_file()` serves a document only when its resolved path is inside `applications/` or `archive/` and its suffix is one of the four in `MIME`, resolving both sides first, since a Windows short name or a `..` can spell one folder two ways. The database, the profile and the code can't be reached through it.

Quick changes, such as passing on a job, run inside the request, through `apply_action()`. Its status button sets only the statuses in `USER_STATUSES`, applied, passed, ghosted and withdrawn: a draft becomes ready only by passing the assay, so no request can mark one ready. Anything long, such as a pan, a Claude run, Refresh resume or interview prep, starts a separate process through `claude_code.spawn_worker()`, detached from the dashboard, so restarting the dashboard never stops a run halfway. For the three runs in the status line, pan, Claude run and tailoring batch, [`tasks.py`](../tools/pyrite/tasks.py) `start()` refuses while one of its kind is going, or the other writing run is, and `begin()` claims a row in the `tasks` table inside a `BEGIN IMMEDIATE` transaction, so a double click can't start two. The worker writes its progress to that row, and `tasks.latest()` reads it back, calling a run failed once its process has gone rather than leaving it "running" for ever. [How Claude runs work](inside-claude-runs.md) covers the runs themselves.

## Who it's guarding against

Each guard below answers a particular threat. Here they are together, with the guard that stops each:

| Threat | Guard |
|---|---|
| Another computer on the network | Listening on `127.0.0.1` only |
| A web page that points its own domain name at your computer (DNS rebinding) | The `Host` check |
| A web page in your browser that makes it send requests here, with an image, a link or a form | `Sec-Fetch-Site`, `Origin` and JSON-only posts |
| Another program or another account on this computer, or a web page a research run was steered to | The dashboard's key |
| A posting, an email or a draft that carries markup or script | Text nodes only, under a strict content security policy |
| Something with the key, or driving your browser, that tries to let drafts say more | The one-time code, and settings the page can't reach |

The request path runs through them in this order, and the first that fails answers:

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

A GET runs steps 1 to 3, with 2 and 3 only for `/api/` and `/files/`. `_guarded()` wraps every request so that it always gets an answer, even a failed one, since a dropped connection tells the page nothing. An unexpected error sends only a plain sentence to the page and prints the traceback to the dashboard's window, because an error's text can quote a database query.

## Localhost, and a port of its own

`make_server()` binds to `127.0.0.1`, so nothing on the network can connect at all. `DashboardServer.server_bind()` adds one thing on Windows: Python's `HTTPServer` turns on `SO_REUSEADDR`, which on Windows lets a second process listen on a port that's already taken, so any program could quietly answer in the dashboard's place. Windows gets `SO_EXCLUSIVEADDRUSE` instead. Elsewhere `SO_REUSEADDR` only lets a restart reuse the port of one that has just closed.

[`launch.py`](../tools/pyrite/launch.py) is careful the other way round: it counts a port as Pyrite's only when its page has `<title>Pyrite</title>` in it, and only ever stops a process whose command line is Pyrite's own `serve`, so another program that holds the port is named and left alone.

## The Host header and DNS rebinding

Listening on localhost doesn't stop a web page. In a DNS rebinding attack, a page at a domain the attacker controls changes that domain's address to `127.0.0.1` after it has loaded. To your browser, requests to that domain are still same-origin, so the page could read whatever answers. What gives it away is the `Host` header, which still carries the attacker's domain name.

`Handler._host_ok()` strips the port from `Host`, lower-cases it, and accepts only `127.0.0.1`, `localhost`, `[::1]` (`ALLOWED_HOSTS`) or a name you listed under `allowed_hosts` in `[dashboard]`, such as a private network name for your phone. A request with no `Host` at all names nothing this server answers to, so it's refused too. `allowed_hosts()` takes only a list of names, matched exactly: a single string used to match any piece of a host name, so now it allows nothing and `pyrite doctor` says so. If `search.toml` can't be read, the check falls back to localhost alone, so the page can still load and say what's wrong with the file.

## Cross-site requests, and JSON only

A page on any website can make your browser send a request to `127.0.0.1:8787` with the right `Host`: an `<img>` tag does it. It couldn't read the answer, but a request alone could start work, such as asking Claude Code whether it's signed in or making the server fetch from GitHub, or open a document. Browsers now say where a request came from in the `Sec-Fetch-Site` header. `_site_ok()` accepts only `same-origin` (the page itself) and `none` (an address typed or a bookmark). Anything else, including `same-site`, which is what another port on this same computer gets, is refused. A client that sends no such header isn't a browser, and the key decides for it.

Posts get two more checks, which predate `Sec-Fetch-Site` and still cover browsers that don't send it. An `Origin` that isn't this server's own host is refused. And only `application/json` is accepted. A form on another site can post only form encodings or plain text without asking first; to send JSON across sites, a browser must ask the server with a CORS preflight, an `OPTIONS` request. This server has no handler for `OPTIONS`, so it never approves one. A posted body over 500,000 bytes (the two routes that carry an uploaded file allow more) is read up to a bound and then refused with 413, because closing on unread bytes resets the connection on Windows and the page would never see why. A connection that stalls is dropped after `Handler.timeout`, 30 seconds, rather than holding a thread.

One limit: browsers don't send `Sec-Fetch-Site` to a plain-http address on your network, such as a name under `allowed_hosts`, so that check doesn't cover those. The key and the `Origin` and JSON checks still do.

## The dashboard's key

Everything above stops websites. None of it stops another program on this computer, which can simply open a connection to `127.0.0.1`. Issue #231, from an adversarial review, made the point: any local process, another account on a shared machine, or a research run that a web page persuaded to fetch `http://127.0.0.1:8787/api/state`, could read the whole search and drive it. So everything under `/api/` and `/files/` now needs a key.

[`dashkey.py`](../tools/pyrite/dashkey.py) keeps it in `~/.config/pyrite/dashboard-key`: `secrets.token_urlsafe(32)`, written to a temporary file opened with mode `0600` and moved into place, so it's never readable by another account, even for a moment. It lives outside the workspace because Claude runs read only the workspace, so none can read it, and because one key then serves the demo and every workspace. A file holding anything shorter than `MIN_LENGTH`, 40 characters, wasn't made here and is replaced.

The launchers and `pyrite open` open the page at `/?key=...` once (`dashkey.link()`). `Handler._take_key()` checks it, sets it as the `pyrite_key` cookie and answers with a redirect to `/`, so the key doesn't stay in the address bar. The cookie is `HttpOnly`, so no script on the page can read it, even one that got in somehow, and `SameSite=Strict`, so the browser never attaches it to a request another site starts. It lasts 400 days (`KEY_COOKIE_SECONDS`), the most a browser keeps a cookie. Each request under `/api/` and `/files/` compares the cookie with the file in constant time, with `hmac.compare_digest()`.

The issue suggested a fresh token at each start, as Jupyter does. A key kept in a file was chosen instead, so a bookmark keeps working for a year, a dashboard that restarts after an update still knows your browser, and `pyrite key` can print a link for a phone that stays good. `pyrite key --new` replaces it when it gets out. The page itself, `/`, needs no key, so a browser without one still loads it and `showKeyNeeded()` in `app.js` says how to get one as soon as a call comes back 401.

## Building the page from text, under a strict policy

Posting text comes from the internet, and so do email subjects and senders. Drafts and notes were written by a model that read postings. If any of it were ever treated as HTML, a posting could put a script on the page, and that script would run with the key's cookie attached and could drive the whole API. So the page never makes HTML from strings. Every element comes from one helper in `app.js`, `h(tag, attrs, ...children)`, which calls `document.createElement` and adds each child as a node or as `document.createTextNode()`. `fill()` swaps an element's children the same way. Nothing in `static/` uses `innerHTML`.

Two kinds of text need more than that. Markdown, in `notes.md` and in Help, goes through `mdInline()` and its block renderer, which build headings, lists, tables and links as elements around text nodes, never parsing HTML. Links go through `safeHref()`, which keeps only `http://` and `https://`, so a `javascript:` address in a posting becomes plain text.

Every response carries the same headers from `Handler._send()`. The content security policy, `CSP`, is:

```text
default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self';
base-uri 'none'; form-action 'none'; frame-ancestors 'none'
```

It's the second wall in case the first ever leaks. Scripts and styles load only from the server's own files, with no inline script or style allowed anywhere, so injected markup couldn't run. `connect-src` and `img-src` limit the page to talking to this server, so even a script that ran couldn't send your data to another site by `fetch` or by an image's address. `frame-ancestors 'none'` stops another site from framing the page to trick a click. The page sets styles through `el.style`, which the policy doesn't govern, so it needs no `'unsafe-inline'`, and a test checks that `app.js` never sets a `style` attribute. `X-Content-Type-Options: nosniff` keeps a browser from reading a served document as something it isn't, `Cache-Control: no-store` keeps the search out of the browser's cache, and `Referrer-Policy: no-referrer` means a posting's site, when you follow its link, isn't told the dashboard's address.

## How the page gets its data

Almost everything the page shows comes from one call, `GET /api/state`, which returns `build_state()`: every job, enriched with its deadline, signals, run states and history, plus the counts, the stage funnel, the to-do list, the sources, the latest field report and the latest of each run. A job's panel adds `GET /api/job/<id>` for the posting's full text and timeline, and Settings, Profile and Help each have their own call.

`build_state()` reads every posting, and the first build after a start takes several seconds. `SharedState` makes it cheap to ask often. A request that comes while a build is going waits for that build and takes its answer, rather than starting a second that would make both slower. The exception is a change: every POST runs inside `STATE.changing()`, which counts it, and a request that comes after a change began gets a build of its own, so a job you just passed never reappears from a build that started before you passed it. `STATE.warm()` starts the first build as the server starts, before the page asks.

The page asks for state when it loads, every 60 seconds while the tab is visible, at once when you come back to it, every 5 seconds while a run is going and every 15 while one waits its turn. Three counters in `app.js`, `changesMade`, `stateAsked` and `stateDrawn`, drop an answer older than the one on screen, or one asked for before a change with a newer request behind it, so a slow answer can't put a job you just moved back where it was. A button that moves a job also moves it on the page at once, through `moveNow()`.

`keepState()` saves each state in the browser's `localStorage`, and `showKept()` draws it the moment the page loads, so a restart shows the last view while the server works out the latest. Each state also carries `server`, an id made when the process started (`SERVER_ID`), and `code`, the commit it started on. When a later answer comes from a different server, `followRestart()` reloads the page onto the new code, unless you have unsaved edits or a dialog open, in which case it tries again at the next refresh.

## How the to-do list is worked out

The to-do list is worked out on the server, inside `build_state()`, never stored. Its items, in the order they're joined:

1. `_setup_orders()`: what `doctor.workspace_todos()` says a new workspace still needs, and `_nothing_kept_order()`, for a search that has never kept a posting though the boards list some.
2. `_orders()`: the job items, each with a rank from 0 (most urgent) to 3, sorted by rank. Rank 0 is scam warnings, possible replies and **Act now**. Rank 1 is **Follow up**, **Wrap up** (from `offers.orders()`), and **Send**, **Check again** and **Closing soon** when the deadline is within `SOON`, 2 days. Rank 2 is the same three further out, **Blocked**, **Posting down** and **Rework**. Rank 3 is **Gone quiet**, **New listing** and **Reach out**.
3. `_gaps_order()`, `worksearch.reminders()` and `interviews.orders()`: gaps that keep coming up, a work search week that's short, and the day a pause runs out.

Scam warnings and possible replies are checked for every job. After those, each job meets one chain of checks in a fixed order, **Act now**, **Posting down**, **Gone quiet**, **Follow up**, **Reach out**, **Blocked**, and lands in the first that fits, so an application that has gone quiet isn't also listed as due a follow-up. **Send** takes at most the five best ready drafts, closing soonest first. **Closing soon** takes five and **New listing** three, each skipping jobs already listed and jobs one of your dealbreakers holds. The list is never kept between builds, so it can't drift from the jobs it describes. `_inbox()` then groups the items by kind, each group with one shared sentence from `INBOX_CAUSES`, so the page can fold many items of one kind under a single heading. [How applications are tracked](inside-tracking.md) covers the statuses and dates these items read.

## Writing settings and profile files

The dashboard writes the profile files a resume is checked against, and `search.toml`, which you also edit by hand and whose comments explain each setting. Three rules hold for every write:

- **The files are fixed by name.** [`profile.py`](../tools/pyrite/profile.py) `FILES` lists the six the Profile tab may write, and a request names a key, never a path.
- **A write names the version it was based on.** The page sends the version of each file it read, a hash of its text, and the server refuses the save with 409 if the file has changed since, such as from another tab or your editor. The write itself happens under one lock, `settings._lock`, which every writer of these files takes.
- **The text from before is kept.** `profile._keep()` copies the old text into `data/history/<key>/` and adds a line to `data/history/log.jsonl` saying why, keeping 50 copies of each file (`HISTORY_KEEP`). History's **Put back** sends that copy through the same save path, so putting back a copy that loosens a check still needs a code. A save of several files is put back whole or not at all.

Files are written by `util.write_atomic()`: a temporary file beside the real one, then `os.replace()` over it, so a reader never sees half a file. `profile.write()` writes several files together, and if one fails it puts back those already written.

[`tomledit.py`](../tools/pyrite/tomledit.py) is how a single setting changes without losing your comments. Python's `tomllib` reads TOML but can't write it, and writing the whole file out again would drop every comment and reorder everything. So `scan()` finds the exact span of each table header and each value, and `set_value()` swaps only that span. An existing value keeps its place, its trailing comment, its line endings and whether it was split over lines. A key that isn't set yet replaces a commented-out example of itself, such as `# model = "opus"` in its own table, or goes after the last key in its table. Then `_checked()` reads the old and the new text and proves the new one reads as the old one with only that change made. If anything else differs, it raises `EditError` and nothing is written. `delete_value()` and `replace_table()` work the same way.

Each part of Settings writes through it with its own limits. [`options.py`](../tools/pyrite/options.py) `save()` changes only keys listed in its `FIELDS`, and refuses outright any result that `confirm.loosening()` or `confirm.file_only()` objects to, since nothing in Settings should loosen a check. [`settings.py`](../tools/pyrite/settings.py) `save()` replaces only the `[promote]` block, for Cities and industries, and proves everything outside it still reads the same. The patterns under `[guard]`, the filters, the port and `allowed_hosts` aren't in either, because anyone at a browser that holds the key could change them.

The database is the one thing that can't be written again from your files. The Profile tab's **Put back** beside a backup posts to `/api/profile/restore`, which calls [`backup.py`](../tools/pyrite/backup.py) `restore()`. It accepts only a copy in `data/backups/` by its own name, refuses while a run is going, copies the database as it stands first so the restore can itself be undone, and then restarts the dashboard, so nothing worked out from the old database stays on the page.

## Confirmation codes for loosening changes

The key says a request came from a browser you gave it to. It can't say a person at this computer chose the change. So a change that lets drafts say more, such as approving a term, taking a name off "Do not use", trusting another source or confirming a draft's line as honest, waits for a six-digit code that [`confirm.py`](../tools/pyrite/confirm.py) sends to this computer's notifications, naming the change. Tightening a check never needs one. [How the fact check works](inside-fact-check.md) covers what counts as loosening. What matters here is that the server decides, by comparing each file before and after in `loosening()` and `unblocked()`, so the page can't talk its way out of it.

`require()` runs inside every profile save, after the checks that would refuse it anyway, so a save that can't go through never costs a notification. `_issue()` makes the code with `secrets.randbelow()`, keeps only a salted hash of it in memory, and binds it to a fingerprint of the exact change: each file's based-on version and a hash of its new text, so a code sent for one change can't approve another. It lasts 120 seconds (`LIFETIME_SECONDS`) and allows 5 wrong tries, and no more than 10 codes go out in 10 minutes, since each one is a notification. The worked example below shows the round trip.

The notification goes through [`notify.py`](../tools/pyrite/notify.py). On Windows and macOS the text travels in environment variables, which only your account can read, and the code is in the title. On Linux `notify-send` takes the text as arguments, which any account can list, so `notify.private()` is false there and the notification only says a code is waiting; `pyrite code` shows it from `data/confirm-code.json`, written readable by your account alone. Two exceptions: a workspace still being set up needs no code, since nothing in it is yours to loosen yet, and `allowed_hosts` can't be changed from the dashboard at all, code or not (`FILE_ONLY`), because a dashboard with no login must never decide which names it answers to.

The code isn't a password. Anyone who can see the screen can read it. It stops a change made from somewhere else, or by something driving the browser, without the person at this computer seeing it named.

## Worked example: approving a term

Say Alex Rivera's draft for Globex Automation's Staff Firmware Engineer role was blocked because it says "Yocto", which isn't in any of Alex's sources. Alex has used Yocto and wants to approve it. This happens in Alex's own workspace; the demo refuses every save.

1. **The list.** Profile › **Blocked words** shows "Yocto". [`blocked.py`](../tools/pyrite/blocked.py) built that row from the `terms_blocked` events the assay logged on each job's timeline.
2. **The click.** Alex chooses **It's true of me**. [`profile/blocked.js`](../tools/pyrite/static/profile/blocked.js) adds the term to its form, and `profileDrafter()` posts `/api/profile/draft` with the step `blocked`, the edits and the versions the page read. `steps.draft()` refuses a stale page, then runs the section's drafter, `_approve()` in [`sections/blocked.py`](../tools/pyrite/sections/blocked.py), which accepts only a term the list holds and appends it to `approved-terms.txt` with `blocked.approve()`, in the file's own line endings. Nothing is written. The answer carries the new text, a diff, and `confirm.summary()`'s phrase, "approve “Yocto” for every draft".
3. **Save.** `profileSave()` posts `/api/profile` with `changes: {terms: <new text>}`, `based_on` and the step. The request passes the guards above, and `do_POST()` counts it as a change.
4. **The refusal that asks for a code.** `_save_profile()` calls `_write_profile()`. `profile._clean()` checks the key is one of `FILES`, that the text has no control characters and stays under 200 KB. `refuse_stale()` compares versions. `confirm.require()` finds a loosening, issues a code, writes `data/confirm-code.json`, sends the notification, titled "Pyrite code: 481 207" on Windows or a Mac, and raises `CodeNeeded`. The server answers 428 with the request id and the list of changes.
5. **The prompt.** `api()` in `app.js` throws with status 428, and `profileSave()` opens `codePrompt()` under the form: "It will approve “Yocto” for every draft." Alex types the six digits and chooses **Confirm**.
6. **The second post.** The same body goes again with `request_id` and `code`. All the checks run again. `require()` finds the waiting code, checks it hasn't expired, recomputes the fingerprint from this body and finds it matches, compares the code in constant time, and clears it.
7. **To disk.** `profile.write()` takes `settings._lock`, reads the file again and checks its version once more, copies the old text to `data/history/terms/<stamp>.txt` with the reason "Blocked words: 1 change", and writes the new text with `util.write_atomic()`.
8. **Back on the page.** The answer is the Profile tab's new view, with new versions. The page shows "Saved. The files as they were before are in History." At the next check of the Globex draft, the assay reads "Yocto" from `approved-terms.txt` and lets it through, and the term leaves Blocked words because a source now holds it.

## Notifications

Besides codes, [`notices.py`](../tools/pyrite/notices.py) tells you what the pan and the daily run found while the dashboard was closed: a run that finished or failed (`after_task()`), mail that looks like a reply or a scam (`mail_found()`), and jobs you're working on that close within two days (`closing()`, at most once a day, with the day remembered in the database under `notified_closing_on`). Each switch is off unless you set `notify_run`, `notify_mail` or `notify_closing` under `[dashboard]`, and the demo never sends one. Each says how many and never which employer or why, so nothing about your search shows on a lock screen. Every one is wrapped in `_quietly()`, so a notification that fails never fails the run it reports on.

## Help

Help serves the guide you're reading from the code folder the dashboard runs from, so it describes the code that's running and needs no network. [`guide.py`](../tools/pyrite/guide.py) `pages()` lists `docs/`, the index first and then pages in the order it links them, and `page()` returns one page's Markdown. A name must match `NAME`, lower-case letters, digits and hyphens, or `README`, and be one of the files the folder lists, so nothing else, such as a device name Windows reserves like `CON`, is ever opened. The page draws it with the same text-node Markdown renderer as notes, turning a link to another page into a Help address. It draws no diagrams, which is why the guide uses plain-text ones. `about()` adds the version, the commit the dashboard started on and the latest release from `CHANGELOG.md`.

## Updates

[`update.py`](../tools/pyrite/update.py) treats GitHub's `main`, as `origin/main` after a fetch, as the latest. `check()` fetches at most once an hour (`CHECK_EVERY`), and the page asks `GET /api/update` once an hour while it's open. `why_not()` turns each reason the update can't be done safely, such as edits of your own to tracked files or commits GitHub's `main` lacks, into a sentence with the git commands to run instead. `why_cant()` refuses a copy with no git, a downloaded copy, or one whose remote is `http://` or `git://`, since anyone on the network could hand over code of their own and the update would run it.

`apply()` only moves forward: `git merge --ff-only`, or switching to `main` when everything on the current branch is already in it and the page said so. If `tools/requirements.txt` changed, it runs `pip install -r` with the Python running Pyrite. The `POST /api/update` route first refuses while a pan, Claude run or tailoring batch is going, since they run the code being replaced. Then `DashboardServer.restart_soon()` stops the server from another thread, and `serve()` starts a new dashboard on the new code (`launch.restart()`, or `launch.replace()` under systemd, which keeps the unit's process). The page polls `/api/alive` until the server id changes, then reloads.

With `auto_update = true`, a background thread, `_auto_updates()`, looks first after 60 seconds and then every 600 (`AUTO_FIRST`, `AUTO_EVERY`), and does what the button does only when nothing would stop the button and no branch switch is needed. `check_updates = false` turns all of it off. Separately, `update.remember_start()` notes the commit the dashboard started on, and `moved()` notices when `git pull` or another branch changed the folder under it, which is when the button offers **Restart to update**. `POST /api/restart` refuses unless the code has moved, so a page can't stop the dashboard for nothing.

## Colours and icons

Every colour the page uses for meaning comes from the variables at the top of [`style.css`](../tools/pyrite/static/style.css), such as `--accent`, `--info`, `--good`, `--warn` and `--bad`, each with a light value in `:root` and a dark one under `prefers-color-scheme: dark`, so the page follows your system and a tone means the same thing everywhere. The values come from the same ramps as the icons, in `art/icons/palette.py`. The only fixed colours left are the white paper of a resume preview. The icons, the wordmark and the crystal's animation strips are drawn from geometry by `art/icons/build.py`, which writes `tools/pyrite/static/icons/`. The PNGs are never edited by hand: change the drawing and build them again. `STATIC_FILES` serves whatever PNGs that folder holds, and a test checks every icon the page asks for is served.
