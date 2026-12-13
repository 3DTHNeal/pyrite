# How postings are found

[All of the guide](README.md) · [How it works](how-it-works.md)

Every morning Pyrite reads the job boards of the companies you watch, keeps the postings that fit your search, and notices which are new, which came back and which came down. No model takes part: it's plain code in [`discover.py`](../tools/pyrite/discover.py), reading boards through [`sources.py`](../tools/pyrite/sources.py) and the web through [`net.py`](../tools/pyrite/net.py). This page covers how boards are read, what every download is held to, how posting text is cleaned, how one job listed several times stays one job, how a closed posting is told from a broken board, and in most detail, how places and dates in a posting are read, with why each was built that way. How a kept posting is scored and ordered belongs to [How postings are ranked](inside-ranking.md), and [Finding and ranking postings](prospects.md) has the settings.

## The morning pan, step by step

The pan is `pyrite sweep`, started at 05:15 by default ([Scheduling and Claude runs](schedule.md)): `pyrite discover`, which is [`discover.py`](../tools/pyrite/discover.py) `run()`, then the mail check. Inside `run()` the order is fixed:

1. **Check the patterns** in `search.toml` (`check_patterns()`). One that can't be read would fail every posting, so the pan stops before reading any board.
2. **Fetch the Census list of places** if home and `radius_miles` are set and it isn't here yet (`nearby.ensure_for()`), so places can be measured before anything is judged.
3. **Undo what an earlier pan couldn't know.** Postings left out for their place while that list was missing, and postings that changed settings may now let in, are forgotten so this pan reads them again (`_places_measured()`, `_let_in_again()`). Prospects are rescored if the scoring code or your settings changed, after a backup (`rescore_if_outdated()`). All of this comes before the boards, so a prospect the rescore drops is already among the rejected ones the boards' listings skip.
4. **Read every watched board**, three at a time, saving each as it finishes.
5. **Take in the reposts** that had to wait until every board was read (`_take_in_deferred()`).
6. **Mark what came down**, board by board, now that every board is saved (`_close_missing()`).
7. **Settle the consequences**: a sent application whose posting has been down `ghost_after_down_days` (14 unless set) with nothing heard becomes ghosted (`settle_gone()`), and a job not yet sent whose firm deadline has passed is passed on (`settle_expired()`).

Each pan is a row in `runs`, with its counts. Step 4 uses only three workers on purpose: heavier loads caused DNS failures across whole sources. It runs against `max_minutes`, 45 unless the command says otherwise, and a board not reached by then fails with "Not reached before the pan's time limit." rather than holding up the rest. A pan that's stopped or crashes still closes its row, marked partial, so it doesn't block the next one, and only a full pan counts as a fresh look at the boards (`last_full_sweep()`).

Then [`tasks.py`](../tools/pyrite/tasks.py) `_sweep()` checks mail ([How reply detection works](inside-mail.md)). Trouble there never fails the pan: it shows on the Sources tab. The 07:00 Claude run waits for a pan that's going, so it judges this morning's postings ([How Claude runs work](inside-claude-runs.md)).

## Which boards are read, and how

You watch a company under `[watch.<kind>]` in `search.toml`, or by pasting its careers page into [Companies to watch](profile.md#companies-to-watch). Every board is read from a feed it publishes for anyone. The module's rule is "No logins, and no scraping of sites that forbid it."

| Board | What Pyrite reads | Shape |
|---|---|---|
| Greenhouse | The board API's job list | Light list, then a call per candidate for its description |
| Lever | The postings API (or its EU one) | Everything in one answer |
| Ashby | The posting API, with pay | Everything in one answer |
| SmartRecruiters | The Posting API, 100 a page | Light list, paged, then a call per candidate |
| Recruitee | The careers site's offers API | Everything in one answer |
| Personio | The careers site's XML feed | Everything in one answer |
| Teamtailor | The careers site's RSS feed | Everything, a page at a time |
| Workable | The listing its careers widget reads | Everything in one answer |
| Workday | The JSON endpoint its own careers pages call | Search results, then a call per candidate |

Each adapter turns its board's answer into the same `Posting`: board, the board's id for it, company, title, location, workplace, link, description, pay and posted date. Some details carry decisions:

- **Light lists save the slow part.** The module was written for a slow connection, so where a board offers a light list, the description is fetched only for a posting whose title matches a role type and whose place isn't ruled out (`_is_candidate()`). The rest are judged on title and place alone.
- **Workday is searched, not listed.** Workday has no published API, so Pyrite calls the endpoint its public pages use, for each search under `[workday] queries`, 20 results a page for up to `max_pages` (2 unless set, 1 to 10). A search never shows everything, so each pan also asks Workday directly about every tracked posting its search left out (`_probe_workday()`). A 404, a 410 or an answer without the posting means gone. Anything else means "couldn't tell", and the job stays as it was.
- **A board read short says so.** SmartRecruiters is read for at most `MAX_PAGES` (20) pages, and Teamtailor until a page brings nothing new. A listing cut off before the end, and every Workday listing, is marked incomplete, so a posting it didn't reach isn't taken as closed.
- **The board's own flags are used where they're reliable.** Unlisted Ashby postings and unpublished Recruitee offers are skipped. Ashby's `isRemote` is true on hybrid roles too, so its `workplaceType` decides, and its address country is added to the location when the location doesn't say it, which gives the place reading below a country to go on. A posting with no id is passed over, since a pan couldn't follow it from one check to the next.
- **XML that declares things is refused.** `_xml()` reads Personio's and Teamtailor's feeds as UTF-8 only and refuses, unread, one that declares a document type or its own entities: a few lines of entities can expand to gigabytes, and no job feed needs them.

**Check by hand** is for what Pyrite won't read: an employer with no public feed, or a site whose terms forbid automated collection, goes under `[[manual_check]]`, and the Sources tab lists it as a reminder. A pasted address is turned into a board by `board_from_url()` from the address alone, fetching nothing. A Workday site on a company's own domain can't be read, because only Workday's hosts say which tenant and server it's on and Pyrite won't open the page to find out, so it's sent to Check by hand, as is any host that isn't one of the nine.

**Board keys can't point anywhere else.** A key goes into its feed's address, so `board_problem()` allows only characters that can't end a path segment or name another host. The five boards added in December 2026 have their keys checked at every pan as well. The older four don't, since their keys were never checked before and a watchlist that works shouldn't start failing.

## What every download is held to

Every request, to a board, to the Census Bureau or to a link you paste, goes through [`net.py`](../tools/pyrite/net.py) `fetch()`, so the same rules hold everywhere:

- **Only `http` and `https`**, with a host. Anything else raises `NotWeb` before a byte is sent.
- **A size limit from the caller**, past which it raises `TooLarge`: 50 MB for a board (`MAX_FEED_BYTES`), 100 MB for a public data file (`MAX_DATA_FILE`), 3 MB for a pasted page ([`link.py`](../tools/pyrite/link.py) `MAX_BYTES`).
- **No gzip bombs.** Requests ask for gzip, and `_gunzip()` unzips only up to the same limit, refusing as soon as the output passes it rather than after. A small answer that would unzip to gigabytes is refused, not unzipped.
- **Timeouts per read**: 60 seconds for a board, so a slow but steady download still finishes, and 20 for a pasted link, since someone is waiting on the dialog.
- **One User-Agent** that says it's Pyrite, and **the wrong kind of content refused before its body is read** when the caller names the types it wants.

A link someone typed or pasted gets one more rule, `public_only`: every address the name gives is checked at the moment of connecting, and the socket goes to the one that passed, so a name that answers public to one lookup and this computer to the next (DNS rebinding) never reaches this computer. Redirects are held to the same rule. Through an HTTP proxy, which looks the name up itself, only the check before connecting applies. A board's feed doesn't need it: the adapter fixes the host, and the key checks keep a key from changing it.

Board reads retry up to three times, 2, 4 and 6 seconds apart, on a 429, a 5xx or a dropped connection (`sources._request_bytes()`), never on `TooLarge`, since asking again would only read it again.

## Posting text is hostile

A posting comes from the internet, and some postings try to instruct the AI tools that screen candidates. The first defence is here: text a person reading the posting wouldn't see is removed before it's stored, so it never reaches Claude. Fencing and tool limits are in [How Claude runs work](inside-claude-runs.md).

[`sources.py`](../tools/pyrite/sources.py) `html_to_text()` keeps only visible text. Its parser drops an element and everything in it when it's a `script`, `style`, `noscript`, `template` or `head`; marked `hidden` or `aria-hidden="true"`; an old `<font color="white">`; or styled to vanish. Styles are judged with whitespace and CSS comments taken out first, so `display:/**/none` counts: `display:none`, `visibility:hidden`, `color:transparent`, clipped to nothing, pushed far off the page, a zero-size box with its overflow hidden, scaled to zero, a font under 2px (or 1.5pt, 0.15em, 15%), opacity of 0.05 or less, or text the color of its own background. Ordinary small print, 0.9em or opacity 0.5, stays.

Then `strip_invisible()` removes every Unicode format character: zero-width spaces and joiners, direction overrides, and the tag block, which can spell out a whole instruction no reader sees. `Posting` does the same to the title, company, location, workplace, link and pay, since those go into Claude's prompts too.

Two smaller choices matter as much. Only Greenhouse, which sends its HTML escaped, is unescaped before parsing: unescaping real HTML would turn text such as `&lt;/div&gt;` into a tag and let hidden text out of its element. And where a board sends HTML and plain text, as Lever and Ashby do, the HTML is read first, because only there can hidden text be told apart.

Nothing in a posting is ever followed as an instruction. What Pyrite reads from its words, such as pay or a closing date, is read by fixed patterns, and the most it can do is reorder a job or pass on it.

## One job, however many listings

The same job often appears once per city, comes back under a new id after it's taken down, or reappears lightly edited. Pyrite keeps one row in `jobs` per job and one in `listings` per board listing, and `_ingest()` decides where a new listing goes:

1. **Filtered out?** It's scored (`score.evaluate()`), checked for not being an opening at all, such as a "talent community" or a scam ([`quality.py`](../tools/pyrite/quality.py)), and for a firm deadline already past (`gate()`). One that fails goes into `rejected` with its reason, title and place, and later pans skip it unread.
2. **An exact twin**: the same fingerprint, `dedupe_key()`, a hash of company, title and the description's first 600 characters. Many employers open every posting with the same paragraph about themselves, so the rest must agree too: `_same_text()` wants 85% of the words in common (`NEAR_TWIN_OVERLAP`).
3. **A Workday requisition twin**: the same requisition id in the link and at least half the title words shared. A Workday repost often returns rewritten under the old id with `-1` added, which the text can't catch.
4. **A near twin**: same company, the same title once short forms are spelled out (`TITLE_WORDS`: "Sr. Firmware Engr" is "Senior Firmware Engineer"), 85% of the words shared, and only against a job that isn't still listed, since two live postings may be two openings.
5. **Otherwise a new job**, logged `found`.

A twin is either the same job listed again or a repost, and `_still_listed()` decides by asking whether the earlier listing is up. Seen by this pan: up. Marked down: not. On a board you watch that this pan couldn't read: up, as far as anyone knows. On a board you've stopped watching: not, since it's never read again. On a board this pan hasn't saved yet: unknown, so the listing waits. Boards finish in whatever order the network allows, and a job moving from one board to another would otherwise be a repost or not depending on which answered first. So possible reposts wait until every board is read and are then taken in in the watch list's order, and the same boards always tell the same story. A board's first pan is a baseline: twins there are one job listed twice, never reposts.

**A repost can't look new.** The job follows its newest listing, so "posting down" means the live one, but `first_posted_at` keeps the earliest date on record, and age, the **New** tag and the age points count from it. A listing is also never younger than the day a pan first found it, since a board can move a date forward unseen (`score.freshness()`). **New** means posted within `new_days`, never reposted or re-dated, no ghost signs, and seen by the latest full pan.

**Re-dates are watched only where they mean something.** `_note_redates()` counts a posted date that jumps forward by more than `redate_tolerance_days`. Only boards whose date is the day a listing was published are checked (`REDATED_BOARDS`, and Workday): Lever and Personio give the day it was created, which never moves, and Greenhouse falls back to the day it was last edited, which would make every typo fix a re-date.

**Postings you add** go through [`postings.py`](../tools/pyrite/postings.py), which never adds the same link twice whatever tracking it picked up (#365). When a board lists one later, `_attach_to_existing()` links it to the board's listing in the same town (`nearby.same_town()`), so the same title elsewhere stays a job of its own, and keeps the board's text beside yours in `board_text` so the board's other listings of it join the job.

## When a posting comes down

`_close_missing()` runs per board after every board is saved, so a job still listed on another board has been seen and isn't touched. For the rest of a board's active jobs that this pan didn't see:

- **A board that failed closes nothing.**
- **A complete listing that's empty closes nothing.** An empty feed is more likely an outage or a moved board than every job closing at once.
- **A complete listing with postings in it** closes every active job it no longer lists.
- **An incomplete listing** closes only what the board confirmed is gone.

Closing sets `posting_closed_at`. A prospect or a draft in progress also moves to Closed. A job you've applied to keeps its status, since where you are isn't the board's to change, until `settle_gone()` marks it ghosted. When a closed listing reappears, `_mark_seen()` puts the job back where it stood and counts a repost only if it was gone `came_back_after_days` or more; a shorter gap was probably a board hiccup. A job you closed yourself stays closed, and a ghosting the pan set is undone.

## A dead board shows as failing

Each board's result goes into `source_status`: when it last ran and last worked, its last error, how many postings it listed and how many your filters leave out, by reason. A failure in one board's fetch, or in saving what it sent, is recorded for that board alone, and the pan goes on. A description that couldn't be fetched isn't recorded as rejected, so the next pan tries again.

The error is shown in plain words (`error_words()`). A 404 or 410 from a board that never answered most likely means a wrong address, and from one that did, that the company closed the board or moved its jobs (`gone_hint()`). A connection that never got an answer points at this computer's network, and a 429, 5xx or timeout passes by itself, so neither is something to mend under Companies to watch. Only boards you still watch are reported (`watched_status()`), or one you dropped would show its last error for good. Failing boards go into the morning briefing, so a broken board never looks like a quiet day. This is the README's [Failing loudly beats going quiet](../README.md#decisions-worth-a-look).

## Reading a place

Places come in every shape: "Hybrid in Madison, WI", "US-WI-Madison", "Washington, D.C.", "Remote - US", "Kassel, DE". [`nearby.py`](../tools/pyrite/nearby.py) and [`score.py`](../tools/pyrite/score.py) read them with plain rules that lean toward keeping a posting you might want.

**Towns and states.** `nearby.towns_and_states()` splits a location on `|`, `;` and " or ". In each place it writes "D.C." as DC, reads Workday's "US-WI-Madison" directly, drops ZIP codes and "United States", splits on commas, slashes, brackets and a spaced dash (Winston-Salem keeps its hyphen), strips words such as remote, hybrid, office and metro area, and splits "Madison WI" with no comma. Then it pairs the last state it finds with the part before it, or after it, as in "Wisconsin - Madison". A state's abbreviation counts only in capitals, so "in" and "or" stay words. A town without its state gives nothing, since it could be any of several.

**Miles from home.** With `home` and `radius_miles` set, places are measured against the Census Bureau's Gazetteer. `nearby.fetch()` asks for the newest year first (2025, 2024, then 2023), refuses a file with under 1,000 places, and keeps only each place's state, name and point in `data/places/`. Each place is indexed under the ways boards write it (`names()`): without "city" or "CDP", run together so "De Forest" finds "DeForest", and by the city's own name where city and county are one government. New York City's boroughs, not on the list, are measured from the city's middle. Distance is great-circle (`miles()`), and the nearest place a posting names counts.

Nothing about you is sent: everyone gets the same file, and the miles are worked out on your computer. Until it's downloaded, your home town still counts by name (`at_home()`). The pan notes when the list went missing, and once it arrives, the postings left out for their place since then that name a town and state are read again. A rescore meanwhile keeps a prospect it can't measure, since by name alone a town a few miles away would be dropped.

**Local, remote, unknown or out.** `classify_location()` tries, in order: your `places` and patterns; within `radius_miles` of home; remote, when you accept remote roles, which is out only when every place it names is abroad or limited to another state ("San Francisco | Toronto" is open from San Francisco, and "Remote - WI" to someone whose home is in Wisconsin); no place, or "3 locations", unknown; anything else out, or unknown if you accept relocation. Your own `remote_home` and `remote_elsewhere` lists replace the built-in remote rules, which assume you're in the US. "Abroad" is `_foreign()`, a list of countries and cities, except that a foreign name with a US state after it is the American namesake, as Paris, Texas, unless the "state" is the country's own code: "Toronto, CA" is Canada, "Pune, IN" India.

**Codes that are a state and a country.** DE is Delaware and Germany, and IN, IL, CO, AR and ID are both too. [`deadline.py`](../tools/pyrite/deadline.py) `state_or_country()` decides:

1. A town Pyrite knows abroad (`_TOWNS_ABROAD`: Hamburg, Bengaluru) names the country.
2. A town the Census list has in that state names the state, and so does one that starts or ends with one, as "Chicago Loop", since the list has no neighbourhoods.
3. A region's code before the country, as HH in "Hamburg, HH, DE", or pay in the country's money, euros for DE, names the country. Pay in US dollars names the state.
4. Once the list is here, a town it doesn't have in that state is abroad.
5. Otherwise the code is read as the state, as it always was.

So "Kassel, DE" is in Delaware until something says otherwise: euro pay puts it in Germany, "US$90,000" keeps it in Delaware, and once the list is downloaded, with no Kassel in Delaware, it's in Germany. A place you list yourself is read the same way with no posting to go on (`score.place_code()`), and once the list has no such town in the state, it matches both, since dropping postings in a place you listed is worse than keeping a few from its namesake. **Where you'll work** says when it read yours as the state, and how to write the country (#404). SK, MH, MP, AS and PR, shared with places abroad, get the same care (`_shared_way()`), and "DE-HH-Hamburg" is read as "Hamburg, HH, DE".

## Reading dates

**When a posting went up.** Each adapter takes the board's date: Greenhouse's first-published (else last update), Lever's and Personio's creation dates, the others' published dates, Teamtailor's RSS date. Workday says "Posted 3 Days Ago", counted back from today, and "Posted 30+ Days Ago", which gives no date (`workday_posted_date()`). `score.parse_date()` turns a timestamp into this computer's day: a posting published at 00:00 UTC on the 7th went up on the 6th in the Americas.

**When it stops taking applications.** Boards have no closing-date field, so `deadline.in_posting()` reads the words. It finds a cue, such as "accepted at least until", "application deadline" or a "Deadline:" label starting a line, and reads the first date within 90 characters, stopping at the sentence's end or at "filled", "posted" or "start", where the words turn to another date. Cues about submitting count only with an application, CV or résumé named, so "submit our 510(k) by June 30" isn't a closing date.

A date with dots, 15.01.2027, is always day first. For slashes, `day_first()` asks the posting's place: the US, Canada and the Philippines write the month first, elsewhere the day, with shared codes read as above. A town written alone takes the country of your place it matches (#412). With no place to go on, euro or pound pay means day first, and otherwise it's the US way. A number over 12 settles it, and a date with no year is the one nearest today within 183 days.

**Firm or a floor.** A date is firm unless worded as a floor: "at least until", "rolling", "until the position is filled", "priority" or "full consideration", "received by" without "must". A bare "The deadline is..." not tied to applying is a floor too, as is a guessed year once it's passed. A floor is shown but never drops a job, because read as firm it would drop a job still open. A deadline in `notes.md` wins over the posting's words, and one you set on the panel wins over both (`for_job()`). A new posting past its firm deadline isn't stored, a rescore never drops a job for a date, and the pan passes on a job not yet sent once its firm deadline has gone, only once, so **Undo pass** sticks. [Deadlines and what to check before applying](applying.md#deadlines-and-what-to-check-before-applying) shows what you see.

## A worked example

Alex Rivera watches Globex Automation's Greenhouse board, with home "Madison, WI" and `radius_miles = 25`.

1. **The light list.** Globex lists 40 postings. One is "Sr. Firmware Engr" in "Hybrid - Fitchburg, WI". The title matches a role type and Fitchburg is a few miles from Madison on the Census list, so Pyrite fetches its description.
2. **Cleaning.** The escaped HTML is unescaped once, and a `<span style="display: none">` telling screening tools to rate the candidate highly is dropped with its contents, as is a zero-width space in the title.
3. **Judging.** It scores above `min_score`, it's a real opening, and "accepted at least until January 15, 2027" is a floor. No twin exists, so it's a new job with Greenhouse's date as `first_posted_at`, and Alex sees it marked **New**.
4. **A second city.** Next week the same text appears for Rockford, IL: an exact twin of a job this pan just saw, so a second listing, not a repost.
5. **Down.** Three weeks later both are gone while 38 others remain. The listing is complete and not empty, so the job is marked down and moves to Closed.
6. **Back.** Ten days later a new id appears with the same title and a few words changed. Once every board is read, it's a near twin of a job no longer listed: a repost. The job follows the new listing, returns to Prospects with one repost against it, and its age still counts from the first date, so it isn't **New** again.

Had the feed come back empty on day 5, nothing would have closed. Had Greenhouse not answered, the board would have shown as failing on the Sources tab, in plain words.
