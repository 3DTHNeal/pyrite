# How postings are found

[All of the guide](README.md) · [How it works](how-it-works.md)

Every morning Pyrite reads the job boards of the companies you watch, keeps the postings that fit your search, and notices which are new, which came back and which came down. No model takes part: it's plain code in [`discover.py`](../tools/pyrite/discover.py), reading boards through [`sources.py`](../tools/pyrite/sources.py) and the web through [`net.py`](../tools/pyrite/net.py). How a kept posting is scored and ordered is in [How postings are ranked](inside-ranking.md), and [Finding and ranking postings](prospects.md) has the settings.

## The morning board check, step by step

The board check is `pyrite sweep`, started at 05:15 by default ([Scheduling and Claude runs](schedule.md)): [`discover.py`](../tools/pyrite/discover.py) `run()`, then the mail check. Inside `run()` the order is fixed:

1. **Check the patterns** in `search.toml` (`check_patterns()`). One that can't be read would fail every posting, so the board check stops before reading any board. So does a check with a list missing from `[scoring]`, which would judge every posting without it.
2. **Fetch the Census list of places** if home and `radius_miles` are set, or a city is named with its state, and it isn't here yet (`nearby.ensure_for()`), so places can be measured before anything is judged.
3. **Undo what an earlier board check couldn't know.** Postings left out while that list was missing, or that changed settings may now let in, are forgotten so this board check reads them again (`_places_measured()`, `_let_in_again()`), as are those a newer scoring may let in (`_read_newer_scoring()`). Those left out before each place in a list was read alone are read again once, 100 a day (`_read_places_again()`), and so, out of the same 100, are those dropped as no opening, a scam or past their date before the text of those was kept (`_read_wording_again()`, #775). The check's summary counts the ones read again for a change to Pyrite's own rules (`rules_again`) apart from those your filters let in. Prospects are rescored if the scoring code or your settings changed, always with a backup first (`rescore_if_outdated()`): with none, the rescore waits and the check's summary says why (#906). A rescore judges every prospect before it writes, and downloads nothing while a write is open, so nothing else waits on the database for longer than the results take to go in (#822).
4. **Read every watched board**, three at a time, saving each as it finishes, with what it has edited in the postings of jobs you haven't sent.
5. **Take in the reposts** that had to wait until every board was read (`_take_in_deferred()`).
6. **Mark what came down**, board by board (`_close_missing()`), ask the links of jobs you haven't sent whether their pages are still there (`_check_links()`), then work out each job from the listings it has left, and judge each prospect whose posting is back up by today's settings (`_settle()`).
7. **Settle what's expired**: a job not yet sent whose firm deadline has passed is passed on (`settle_expired()`), unless its board has moved the date.

The mail check comes next, and last of all `settle_gone()`: a sent application whose posting is down, with nothing heard or done for `ghost_after_down_days` (14 unless set), becomes ghosted. It waits for the mail so an invitation is seen first, and it runs whether or not the mail could be read. `pyrite discover`, which reads no mail, ends with it too.

Each board check is a row in `runs`, with its counts. Step 4 uses only three workers because, the code's comment says, heavier loads caused DNS failures across whole sources. A board not reached within `max_minutes` (45 unless the command says otherwise) fails with "Not reached before the board check's time limit." One still being read `MARGIN_MINUTES` (6) after that fails the same way, and the board check goes on without it: the workers (`_as_read()`) are threads a hung read can't keep the process alive with (#820). A board check that's stopped or crashes still closes its row, marked partial, and only a full board check counts as a fresh look at the boards (`last_full_sweep()`).

One you stop on the dashboard (#790) ends at step 4: it keeps the boards it has saved, gives up the ones it's reading, and leaves every later step to the next check, so it closes no job and marks no board it didn't get to as failing. Its row is marked partial too. Stopped during step 6, it takes no link's answer and settles no job, and stopped after that, it skips the mail and so `settle_gone()` as well.

Then [`tasks.py`](../tools/pyrite/tasks.py) `_sweep()` checks mail ([How reply detection works](inside-mail.md)), where trouble never fails the board check. The 07:00 Claude run waits for a board check that's going, so it judges this morning's postings ([How Claude runs work](inside-claude-runs.md)).

## Which boards are read, and how

You watch a company under `[watch.<kind>]` in `search.toml`, or by pasting its careers page into [Companies to watch](profile.md#companies-to-watch). Every board but Workday and Oracle is read from a feed it publishes for anyone. The module's rule is "No logins, and no scraping of sites that forbid it."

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
| Oracle | The JSON endpoint its own careers pages call, 100 a page | Light list, paged, then a call per candidate |
| Workday | The JSON endpoint its own careers pages call | Search results and every job near you, then a call per candidate |

Each adapter turns its board's answer into the same `Posting`. Some details carry decisions:

- **Light lists save the slow part.** The module was written for a slow connection, so from a light list a description is fetched only for a posting whose title and place could pass (`_is_candidate()`).
- **Workday is searched, not listed.** Pyrite runs each search under `[workday] queries`, 20 results a page for up to `max_pages` (2 unless set, 1 to 10). A search never shows everything, so each board check also asks Workday directly about every tracked posting its search left out (`_probe_workday()`), unless the posting's own link is on another of the company's sites, as after you change the site you watch: a 404, a 410, a 403 with Workday's own code for a posting taken down (`S22`) or an answer without the posting means gone, and anything else, such as any other 403, leaves the job as it was.
- **A company can have several Workday sites, each a board of its own** (#796). The first is keyed by its tenant, `workday:acme`, as every one was before there could be two, so nothing stored had to move. Another is keyed `workday:acme/Campus`, by its tenant and site, which `[watch.workday]` writes as `"acme/Campus"` and `sources.workday_tenant()` reads. So changing or removing one closes nothing found on the other. `watch_problem()` refuses a key that names another site than its entry's, since the key is what tells one site's jobs from the other's.
- **Workday jobs near you are read by place.** A search reads only its first pages, so on a large employer's site most jobs near home never came up. `workday_near()` reads the site's own list of places, picks the ones in your area or a preferred city's (`_near()`), and reads every job there, whatever its title, up to `WORKDAY_NEAR_PAGES` (20) pages. A site with no such place costs one request. A page that fails, or the check's time limit, ends the sweep and keeps what it and the searches found, and the run says which sites weren't read whole.
- **A text that didn't come is asked for again.** A prospect stored with no text, or a posting left out for the score it got without it, is read again by the next checks until its text has been read once: `TEXTS_A_DAY` (25) a day at most, taking turns, so one that can't be read holds up nothing. The prospect is then judged with it, as a rescore would. One you've sent keeps the record it was sent with.
- **A board read short says so.** SmartRecruiters and Teamtailor are read for at most `MAX_PAGES` (20) pages, and an Oracle board for `ORACLE_PAGES` (50), Teamtailor stopping sooner once a page brings nothing new. A listing cut off before the end, an Oracle one with fewer jobs than its own total, and every Workday listing, is marked incomplete, so a posting it didn't reach isn't taken as closed.
- **The board's own flags are used where they're reliable.** Unlisted Ashby postings and unpublished Recruitee offers are skipped. Ashby's `isRemote` is true on hybrid roles too, so its `workplaceType` decides. A posting with no id is passed over, since a board check couldn't follow it from one check to the next.
- **XML that declares things is refused.** `_xml()` refuses, unread, a Personio or Teamtailor feed that declares a document type or its own entities: a few lines of entities can expand to gigabytes.

**Check by hand** (`[[manual_check]]`) is for an employer with no public feed, or a site whose terms forbid automated collection: the Sources tab lists it as a reminder. A pasted address is turned into a board by `board_from_url()` from the address alone, fetching nothing. Any other host is refused with a note to paste where a job's Apply button goes or add it under Check by hand, including a Workday site on a company's own domain, since only Workday's own hosts say which tenant and server a site is on.

**Board keys can't point anywhere else.** A key goes into its feed's address, so `board_problem()` allows only characters that can't end a path segment or name another host. Every board check looks at it again, except for Greenhouse, Lever and Ashby keys, which the code's comment says were never checked before, and a watchlist that works shouldn't start failing.

## What every download is held to

Every request, to a board, the Census Bureau or a link you paste, goes through [`net.py`](../tools/pyrite/net.py) `fetch()`:

- **Only `http` and `https`**, with a host. Anything else raises `NotWeb` before a byte is sent.
- **A size limit from the caller**, past which it raises `TooLarge`: 50 MB for a board (`MAX_FEED_BYTES`), 100 MB for a public data file (`MAX_DATA_FILE`), 3 MB for a pasted page ([`link.py`](../tools/pyrite/link.py) `MAX_BYTES`). A gzip answer is unzipped only up to the same limit, refused as soon as it passes it (`_gunzip()`).
- **Timeouts per read**: 60 seconds for a board, so a slow but steady download still finishes, and 20 for a pasted link, since someone is waiting on the dialog.

A link someone typed or pasted gets one more rule, `public_only`: every address the name gives is checked at the moment of connecting, and the socket goes to the one that passed, so a name that answers public to one lookup and this computer to the next (DNS rebinding) never reaches this computer. Redirects are held to the same rule. Through an HTTP proxy, which looks the name up itself, only a check before connecting applies.

Board reads retry up to three times, 2, 4 and 6 seconds apart, on a 429, 500, 502, 503 or 504 or a dropped connection (`sources._request_bytes()`), never on `TooLarge`, since asking again would only read it again.

## Posting text is hostile

Some postings try to instruct the AI tools that screen candidates. The first defence is here: text a reader wouldn't see is removed before it's stored, so it never reaches Claude. The rest is in [How Claude runs work](inside-claude-runs.md).

[`sources.py`](../tools/pyrite/sources.py) `html_to_text()` keeps only visible text. Its parser drops an element and everything in it when it's a `script`, `style`, `noscript`, `template` or `head`; marked `hidden` or `aria-hidden="true"`; an old `<font color="white">`; or styled to vanish. Styles are judged with whitespace and CSS comments taken out first, so `display:/**/none` counts. Vanishing covers `display:none`, `visibility:hidden`, clipping, pushing off the page, a zero-size box, scaling to zero, a font or opacity too small to read (`TINY_FONT`, `FAINT_OPACITY`), and text the color of its own background. Ordinary small print, 0.9em or opacity 0.5, stays.

Then `strip_invisible()` removes every Unicode format character: zero-width spaces and joiners, direction overrides, and the tag block, which can spell out a whole instruction no reader sees. It removes half an emoji too, which a site leaves when it cuts its text at a length, and which can't be saved. `Posting` does the same to every field it's given, the description included, so no board's reader can forget to (#819), and `postings.py` to a posting you paste.

Only Greenhouse, which sends its HTML escaped, is unescaped before parsing: unescaping real HTML would turn text such as `&lt;/div&gt;` into a tag and let hidden text out of its element. Where a board sends HTML and plain text, as Lever and Ashby do, the HTML is read first, because only there can hidden text be told apart.

Nothing in a posting is ever followed as an instruction. What Pyrite reads from its words, such as pay or a closing date, is read by fixed patterns, and the most that can do is reorder a job, leave it out or pass on it.

## One job, however many listings

The same job often appears once per city or comes back under a new id, lightly edited. Pyrite keeps one row in `jobs` per job and one in `listings` per board listing, and `_ingest()` decides where a new listing goes:

1. **Filtered out?** It's scored (`score.evaluate()`), checked for not being an opening, such as a "talent community" or a scam ([`quality.py`](../tools/pyrite/quality.py)), and for a firm deadline already past (`gate()`). One that fails goes into `rejected` with its reason, and later board checks skip it unread. One dropped for its wording (`WORDING`) goes in with its text and the sentence, and each later check that finds it listed judges it again by the rules of the day, with the text the board sent or the one kept, so with no request (`_worded_again()`). **Keep it** makes a job of it (`keep_anyway()`), whose `kept_anyway` tells `judge()`, `_ingest()` and `deadline.expired()` to leave its wording be (#775).
2. **An exact twin**: the same fingerprint, `dedupe_key()`, a hash of the title and the description's first 600 characters, from one employer. That's one name however it's spelled, by `util.employer_key()`, or one board, whose jobs are still its own after you change the company's name (`_one_employer()`, #769), so two employers whose agency posts one text stay apart. Many employers open every posting with the same paragraph about themselves, so the rest must agree too: `_same_text()` wants 85% of the words in common (`NEAR_TWIN_OVERLAP`). A posting with no text matches nothing this way, not even another with none: a wrong join is silent and can't be undone.
3. **A Workday requisition twin**: the same requisition id in the link, on any of the tenant's sites, and at least half the title words shared. A Workday repost often returns rewritten under the old id with `-1` added, which the text can't catch.
4. **A near twin**: one employer's, told as for an exact twin, the same title once short forms are spelled out (`TITLE_WORDS`: "Sr. Firmware Engr" is "Senior Firmware Engineer"), 85% of the words shared, and only against a job that isn't still listed, since two live postings may be two openings.
5. **Otherwise a new job**, logged `found`.

A twin is either the same job listed again or a repost, and `_still_listed()` decides by asking whether the earlier listing is up: seen by this board check, or on a watched board this board check couldn't read, it's up; marked down, or on a board you've stopped watching, it isn't; on a board this board check hasn't saved yet, it's unknown. Boards finish in whatever order the network allows, so possible reposts wait until every board is read and are then taken in in the watch list's order, and the same boards always tell the same story. A board's first check is a baseline: twins there are one job listed twice, never reposts.

**A job is its best listing.** Each listing keeps its own link, place and workplace, and once every board is read `_follow()` has each unsent job follow the best one still up: one that passes your filters before one that doesn't, then near home, remote, unclear and far (`BEST_PLACE`), then the one it follows already. The job takes that listing's link and place, and is scored there. The order the listings came in changes nothing, a rescore picks the same way, and a move is never a repost. The panel names the other places (`also_listed()`). A known listing keeps the workplace it was stored with, except that the first check after an update to these rules takes each board's again (`_read_workplaces_again()`), since older ones read "Remote; not hybrid" as hybrid. Three kinds are held back:

- A job you've sent keeps its record. Only its closing follows its listings.
- One you added keeps the place and score you gave it, and moves only when its own listing comes down.
- One you passed on stays passed, unless it was far away and this board check saw it near you. Then it's a prospect again, once, with the reason on its timeline.

**A repost can't look new.** The job follows its newest listing, so "posting down" means the live one, but `first_posted_at` keeps the earliest date on record, and age and the **New** tag count from it ([How postings are ranked](inside-ranking.md#priority-age-reposts-and-preferences)).

**Re-dates**, a posted date that jumps forward by more than `redate_tolerance_days` (`_note_redates()`), are counted only on boards whose date is the day a listing was published (`REDATED_BOARDS`, and Workday). Lever and Personio give the day it was created, which never moves, and Greenhouse falls back to the day it was last edited.

**Postings you add** go through [`postings.py`](../tools/pyrite/postings.py), which never adds the same link twice, whatever tracking it picked up (#365) and whether it is the posting or its apply page (#866). When a board lists one later, `_attach_to_existing()` links it to the board's listing in the same town (`nearby.same_town()`), so the same title elsewhere stays a job of its own. When your filters had left that listing out already, adding the job, or changing what it says, forgets that (`meet_again()`), so the next check meets the listing and links it (#771). A listing is that job's by its link, by its town, or, for a job with no place, by being the only one its company lists with that title (`_listed_as()`). All of these take a company by any spelling of its name (`_spellings()`), but where the two spellings differ the texts have to agree as well, except by the link, since a name alone never joins two postings (#769). A listing that spells the name another way is noted once on the job's timeline (`_note_spelling()`). A rescore never leaves out one you added, linked or not.

## When a posting comes down

`_close_missing()` runs per board after every board is saved, and marks listings. `_settle()` then closes a job once none of its listings is up on a board you watch, so one still listed elsewhere only moves, and one whose company changed boards closes with its new listing. For a board's listings that this board check didn't see:

- **A board that failed closes nothing.** But a listing on a board that checks haven't been able to read for `ghost_after_down_days` (14 where that's 0), or that you no longer watch, no longer keeps a job up that came down everywhere else (`_as_known()`, #911). The days count from the first check that missed the board (`_out_of_reach()`), so one failed read after weeks with the computer off marks nothing down.
- **A complete listing that's empty closes nothing.** An empty feed is more likely an outage or a moved board than every job closing at once.
- **A complete listing with postings in it** takes down every listing it no longer has.
- **An incomplete listing** takes down only what the board confirmed is gone.

Closing sets `posting_closed_at`, and a job you haven't sent moves to Closed, a draft ready to send included, which the check's summary and To do name. A job you've applied to keeps its status until `settle_gone()` marks it ghosted. When a closed listing reappears, `_mark_seen()` puts the job back where it stood, a prospect scored by today's settings and left out if they don't take it (`score_returned()`, #809), undoing a ghosting the board check set but not a job you closed yourself, and counts a repost only if it was gone `came_back_after_days` or more; a shorter gap was probably a board hiccup.

### When its page is gone

Some boards go on listing a posting whose page is gone, and no board says anything about a job you added by its link. So a check of every board also asks the link of each job you haven't sent (`_check_links()`), a few sites at a time and one link after another on each, for up to `LINK_MINUTES` (10), in another order each time. `link.answer()` reads what comes back: only a 404 or a 410, or for a Workday link what its own data says, since its page answers the same either way, means gone. A block, a sign-in page, a busy site or a dropped connection means nothing, and gone has to be said twice in the check.

A listing whose page is gone is marked in `listings.gone_by`: `link` when its link said so, `you` after **Posting is gone**, and `kept` once you've put the job back, which holds until the link is found up. Then `_settle()` treats it as down, whatever its board lists: the job follows another listing that's up, or closes. It's back when the link works again, asked for 14 days (`LINK_ASKED_AGAIN_DAYS`) or for as long as a board lists it, or when the board drops the listing for `came_back_after_days` and lists it anew.

When every link asked about on a board is gone, it may be the site that moved or broke. With `WHOLE_SITE` (3) or more, or when a few other postings on that board are gone as well, `_whole_sites()` closes nothing and the check's summary names the employer, unless the board hasn't listed those jobs for 14 days either.

## A dead board shows as failing

Each board's result goes into `source_status`: when it last ran and last worked, its last error, and how many postings it listed and your filters leave out. A failure in one board's fetch or save is recorded for that board alone, and the board check goes on.

`board_verdict()` reads that row once, and Sources, **Companies to watch** and `pyrite health` all go by what it says:

- **A posting that fits whose text couldn't be read** is counted and named in `source_status.missed` (`_missed()`), whether its request failed or the time limit came first, and the check's summary says so (#758). The count is out of all the board lists that fit, with the ones read before. When the text of none has ever been read, the board is failing, though what it lists is still taken in, and `pyrite health` counts it as a board that gives no text, never as one that wasn't read. A single one that's gone by then came down between the two requests, and isn't news. None is recorded as rejected, so the next board check tries again.
- **A posting that can't be saved** is taken back by itself, with what it counted, and named the same way. The rest of the board's are kept (#819).
- **A board that listed postings and lists none** says "Listing nothing since" the first such day, `empty_since`, from the second day on, and one never seen with a posting says to check its address (#772). Neither is a failure: a small company often has nothing open, so no alert, to-do or closed job comes of it. A Workday site says "Finding nothing", since Pyrite sees only what its searches and the places near you find.

The error is shown in plain words (`error_words()`): a 404 or 410 from a board that never answered most likely means a wrong address, and from one that did, that the company closed the board or moved its jobs (`gone_hint()`). Failing boards you still watch go into the daily run's briefing, so a broken board never looks like a quiet day. This is the README's [Failing loudly beats going quiet](../README.md#decisions-worth-a-look).

## Reading a place

Places come in every shape: "Hybrid in Madison, WI", "US-WI-Madison", "Remote - US", "Kassel, DE". [`nearby.py`](../tools/pyrite/nearby.py) and [`score.py`](../tools/pyrite/score.py) read them with plain rules.

**Towns and states.** `nearby.towns_and_states()` splits a location on `|`, `;` and " or ". In each place it reads Workday's "US-WI-Madison" directly, drops ZIP codes, "United States" and words such as remote, hybrid and metro area, and splits the rest on commas, slashes, brackets and a spaced dash, so Winston-Salem keeps its hyphen. Then it pairs the state it finds with the part before it, then the part after it, as in "Wisconsin - Madison". A place that names more than one state has each town in the state beside it alone, by `towns_beside()`. A state's abbreviation counts only in capitals, so "in" and "or" stay words. A town without its state gives nothing, since it could be any of several. Distances use `towns_beside()`, which takes each town with the state it's written beside and no other, so "Madison, AL / Chicago, IL" isn't near Madison, IL.

**Miles from home.** With `home` and `radius_miles` set, places are measured against the Census Bureau's Gazetteer. `nearby.fetch()` asks for the newest year first (2025, 2024, then 2023), refuses a file with under 1,000 places, and keeps only each place's state, name, point and land area in `data/places/`. Each place is indexed under the ways boards write it (`names()`), so "De Forest" finds "DeForest". Distance is great-circle (`miles()`), and the nearest place a posting names counts.

**A city's area.** `area()` counts a town you name with its state as every place within `area_miles` (20) of its edge. The edge is the radius of a circle with the city's land, capped at 20 miles (`_edges()`), since distances run between middles and a suburb of a large city can be 25 miles from its middle and next door to its edge. A list kept before Pyrite kept the land is downloaded again for this (`outgrown()`), and measures from middles until it is.

Nothing about you is sent: everyone gets the same file. Until it's downloaded, your home town still counts by name (`at_home()`). Once it arrives, the postings left out for their place while it was missing that name a town and state are read again (`_places_measured()`), and a rescore meanwhile keeps a prospect it can't measure, since by name alone a town a few miles away would be dropped.

**Local, remote, unknown or out.** `classify_location()` tries, in order: your `places` and patterns; the area of one of your `places`; within `radius_miles` of home; remote, when you accept remote roles, which is out only when every place it names is abroad or limited to another state ("San Francisco | Toronto" is open from San Francisco, and so are "Chicago, IL or Hamburg, DE" and "Austin, TX / Hamburg, DE": within a place, a part after " or " or a slash with spaces round it that names a US state and isn't abroad keeps the job, while one the lists don't know, as Vancouver in "Toronto or Vancouver", doesn't, and a limit to states is read on the whole, so "Remote - CA or NY" is open only from those states); a place that leaves it open, unknown: none, "3 locations", "Multiple Locations", your own country or state, or your town, or one in your area, with no state (`names_no_town()`, `lists_your_town()`), alone or as one of those listed, unless the rest of the list says abroad, as in "Ottawa | Canada" (`_listed_abroad()`); anything else out, or, if you accept relocation, kept as `elsewhere`. `placed()` gives that answer before relocation comes into it, and says `far` for an onsite job somewhere else. A board's workplace field is read by `workplace_kind()`, so "Fully Remote" is remote and "Not remote" isn't. Your own `remote_home` and `remote_elsewhere` replace the built-in remote rules, which assume you're in the US. "Abroad" is `_foreign()`, a list of countries and cities, except that a foreign name with a US state after it is the American namesake, as Paris, Texas, unless the "state" is the country's own code: "Toronto, CA" is Canada, "Pune, IN" India.

**Codes that are a state and a country.** DE is Delaware and Germany, and IN, IL, CO, AR and ID are both too. Which one a code means matters in two places: which way a posting writes its dates (below), and what a place you list under `[location]` matches. It doesn't change whether a posting is local, remote or out, which goes by the rules above. [`deadline.py`](../tools/pyrite/deadline.py) `state_or_country()` decides, in this order:

1. A town Pyrite knows abroad (`_TOWNS_ABROAD`, such as Hamburg or Bengaluru, or a city `_foreign()` knows) names the country.
2. A town the Census list has in that state names the state, and so does one that starts or ends with one, as "Chicago Loop", since the list has no neighbourhoods.
3. A region's code before the country, as HH in "Hamburg, HH, DE", or pay in the country's money, euros for DE, names the country. Only after that does pay in US dollars name the state.
4. Once the list is here, a town it doesn't have in that state is abroad.
5. Otherwise nothing says, and the code is read as the state, as it always was.

So a posting in "Kassel, DE" has its dates read the US way until something says otherwise: euro pay makes it Germany even beside a dollar figure, "US$90,000" with no euros keeps it Delaware, and once the list is downloaded, with no Kassel in Delaware, it's Germany. A place you list is read the same way with no posting to go on (`score.place_code()`), except that once the list has no such town in the state it matches both: dropping postings in a place you listed is worse than keeping a few from its namesake. **Where you'll work** says when it read yours as the state, and how to write the country (#404). For dates, SK, MH, MP, AS and PR, shared with places abroad, get the same care (`_shared_way()`), and "DE-HH-Hamburg" is read as "Hamburg, HH, DE".

## Reading dates

**When a posting went up.** Each adapter takes the board's date: Greenhouse's first-published (else last update), Lever's and Personio's creation dates, Workday's start date, and the others' published dates. Workday's search results, which re-dates are checked against, say "Posted 3 Days Ago", counted back from today, or "Posted 30+ Days Ago", which gives no date. `score.parse_date()` turns a timestamp into this computer's day: a posting published at 00:00 UTC on the 7th went up on the 6th in the Americas.

**When it stops taking applications.** Boards have no closing-date field, so `deadline.in_posting()` reads the words. It finds a cue, such as "application deadline" or a "Deadline:" label starting a line, and reads the first date within 90 characters of it (`_CUE_REACH`), stopping at the sentence's end or at "filled", "posted", "start" or "begins", where the words turn to another date. Cues about submitting count only with an application, CV or résumé named, so "submit our 510(k) by June 30" isn't a closing date.

A date with dots, 15.01.2027, is read day first. For slashes and dashes, `day_first()` asks the posting's place: the US, Canada and the Philippines write the month first, elsewhere the day, with shared codes read as above. A town written alone takes the country of your place it matches (#412). With no place to go on, euro or pound pay means day first, and otherwise it's the US way. A number over 12 settles it, and a date with no year is the one nearest today within 183 days.

**Firm or a floor.** A date is firm unless worded as a floor, such as "at least until", "until the position is filled" or a date for priority, or unless it's a bare "The deadline is..." not tied to applying, or a guessed year that has passed. Only priority for those who apply by the date makes a floor (`_SOFT`): "priority consideration", "Priority deadline:", "Priority application deadline:", "to ensure priority", "will receive priority". Priority for a kind of candidate, as in "(priority given to internal candidates)", leaves the date firm. A floor doesn't end the reading: the first firm date after it that's later wins, so "Priority deadline: January 15. Applications close March 1." closes on March 1. A cue that says nothing of what closes, such as "closes on" or "will close" (`_BARE_CLOSE`), beats a floor only in a sentence about applying or the posting, so an office closing for the holidays doesn't. With no floor before it, one is set aside only where what closes is plainly something else, such as an office, a site, a holiday or benefits enrollment (`_NOT_THE_POSTING`), so "This opportunity closes on March 3", "The listing closes on March 3" and a label, as "Closing on March 3", are closing dates: a missed deadline costs more than a false one. A floor is shown but never drops a job. A deadline in `notes.md` wins over the posting's words, and one you set on the panel wins over both (`for_job()`). A new posting past its firm deadline isn't stored, a rescore never drops a job for a date, and the board check passes on a job not yet sent once its firm deadline has gone, only once, so **Undo pass** sticks. [Deadlines and what to check before applying](applying.md#deadlines-and-what-to-check-before-applying) shows what you see.

**When a board edits its posting** (#764). A job you haven't sent takes the new title, place, pay and text (`_take_edit()`), is scored again, and has a line on its timeline for what changed. The words of two texts are compared, not their spaces or marks (`_print()`). A board that sends every text is compared by it at every check. Greenhouse, SmartRecruiters, Oracle and Workday list without the text, so `listings` keeps what the list said at the last check (`_as_listed()`), and one request for the posting is made only when the title, place, workplace or date in the list is another (`_moved_in_list()`). An edit of the text with none of those can't be seen. One whose request fails is asked about again at the next check. A listing from before the list was kept is noted first, and nothing is asked.

What you wrote in stays: the pay and text you gave a posting, and everything of a job you added, unless it's word for word what the board said before. The board's text then goes in `jobs.board_text`, which tells its other listings. A job with several listings takes the edits of the one it follows, and only the place of the others. One you acted on is scored again and never left out for an edit.

A ready draft stays ready: it's judged by `posting.md`, the posting it was written from, which an edit doesn't touch. `meta` keeps what changed since, for the line above **I applied** (`changed_since_drafted()`), for as long as `posting.md` is the one it was noted beside. **Draft again**, and the daily run on a blocked draft, first save the posting as it is now, and put the old one back with the old draft if the new one isn't kept.

**A date the board moved.** A new firm date in an edited text goes into `jobs.board_closes_on`, or an empty one where the text gives none any more, with a line on the timeline. Before a check passes on a job its board still lists, it also reads the date in today's posting, with one request where the board lists without the text (`_overdue()`, `_moved_to()`). What that is compared with is the date the job would be passed for, so a date in the notes that has gone by gives way to one ahead in the posting, even one the board never moved. It wins over the notes, which were written from the posting as it was. The date you set wins over all of them. When today's posting can't be read, or comes with no text, the job waits for the next check, and the daily run, which reads no board, leaves it too, for as long as its listing counts as up.

## A worked example

Alex Rivera watches Globex Automation's Greenhouse board, with home "Madison, WI" and `radius_miles = 25`.

1. **The light list.** Globex lists 40 postings. One is "Sr. Firmware Engr" in "Hybrid - Fitchburg, WI": its title matches a role type and its place is local, so Pyrite fetches its description.
2. **Cleaning.** A `<span style="display: none">` telling screening tools to rate the candidate highly is dropped with its contents, as is a zero-width space in the title.
3. **Judging.** It scores above `min_score`, it's a real opening, and "accepted at least until January 15, 2027" is a floor. No twin exists, so it's a new job with Greenhouse's date as `first_posted_at`, and Alex sees it marked **New**.
4. **A second city.** Next week the same text appears for Rockford, IL, which the example lists as local. It's an exact twin of a job that board check also saw listed, so a second listing, not a repost. Were the first one's place far from home, the job would now follow this one.
5. **Down.** Three weeks later both are gone while 38 others remain. The listing is complete and not empty, so the job is marked down and moves to Closed.
6. **Back.** Ten days later a new id appears with the same title and a few words changed. Once every board is read, it's a twin of a job no longer listed: a repost. The job follows the new listing and returns to Prospects with one repost against it, its age still counted from the first date, so it isn't **New** again.

Had the feed come back empty on day 5, nothing would have closed, and had Greenhouse not answered, the board would have shown as failing.
