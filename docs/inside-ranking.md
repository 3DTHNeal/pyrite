# How postings are ranked

[All of the guide](README.md) · [How it works](how-it-works.md)

Every posting a board check reads goes through plain code before Claude sees any of it. Some checks drop a posting, some move it up or down the list, and some only mark it so you can decide. A worked example is at the end. [Finding and ranking postings](prospects.md) has the settings. How a board check reads boards and places is in [How postings are found](inside-discovery.md).

## Two numbers: the score and the priority

- **The score** ([`score.py`](../tools/pyrite/score.py) `evaluate()`) decides whether a posting is kept at all and whether it may be tailored. It's worked out when a board check finds the posting and stored on the job's row in `data/pyrite.db`, with its reasons (`score_reasons`), role type (`track`), flags and kind of place (`location_kind`). The marks themselves follow your settings as they stand: every load reads the posting for them again (`flags_now()`), and only the points wait for a rescore.
- **The priority** (`rank` in the code) decides the order you, the to-do list and the daily run see things in. It's the score plus or minus points for age, reposts, preferred cities and industries, being in your area, pay, rarity, distance and past rejections. It's never stored: `score.freshness()` and [`signals.py`](../tools/pyrite/signals.py) `read()` work it out each time the dashboard loads or a run builds its queue.

Claude's verdict, the fit, is a third measure and a different kind: the score and priority hold the posting against what you asked for in `search.toml`, and the fit holds your record against the posting. Drafts ready to send go by whether the place is closed to you, those last, then whether the closing date has gone by (`deadline.past()`), those after the rest, then a deadline within `decide_days`, then whether the posting looks live (`_doubt()`, #865: a possible ghost goes last, after one that wasn't on its board when the last full check read it, and a board that couldn't be read counts against nothing), then fit, where one with no verdict goes with the good ones, then priority ([`pipeline.py`](../tools/pyrite/pipeline.py) `send_order()`), and `send_reasons()` says, on each, which of those decided its place against its neighbour. A draft's place is judged on every load, not only when it was found: `place_now()` reads it with `score.place_kind()`, marks one outside your area and sets `out_of_reach` on one the filters would refuse today, with nothing stored and no points changed. One also listed where you can take it is left as it was, since the next board check has it follow that listing. `fit_disagreement()` writes one line for the job panel when the score and the fit fall far apart, a score in the upper half of those from `tailor_min_score` to 100 with a stretch or skip, or one under `tailor_min_score` with a strong fit. Both explain; neither changes a number or the order.

The split is deliberate. What's kept depends on what doesn't change: the title, the place and the posting's words. What's first depends on what changes daily: age, reposts, and how the pay compares with postings seen since, so a stored priority would be wrong by tomorrow. And since nothing in the priority can drop a posting, a change to `[freshness]` or your preferred cities shows at the next refresh with nothing to rescore.

```text
A board's posting
  1. Title       exclude_titles, then each [[track]] in turn       no match: dropped ("title")
  2. Place       local, remote, unknown or out                     out: dropped ("location")
  3. Score       title + seniority + place + skills - flags        under min_score: dropped ("score")
  4. Opening?    a talent pool, or a posting with no opening       dropped ("not_open")
  5. Deadline    its own firm deadline has gone by                 dropped ("expired")
     Stored, with its score and reasons.
  6. Priority    on every load: age, reposts, promotion, in your area, pay, rarity, distance, rejections
  7. Dealbreakers                                                  held back from runs, never dropped
  8. Claude      the daily run's verdict: strong, good, stretch or skip
```

Steps 1 to 3 are `evaluate()`. Step 4 is [`quality.py`](../tools/pyrite/quality.py) `rejection()` and step 5 is [`discover.py`](../tools/pyrite/discover.py) `gate()`, both called from `_ingest()` only for a posting that passed the first three. A dropped posting goes into the `rejected` table with its reason, so later board checks pass over it. One dropped by step 4 or 5 keeps its text there, is judged by them again at each check, and can be kept from **Sources**.

## Matching the title

`match_track()` reads the title in a fixed order. **`exclude_titles`** come first, each as a whole word so "intern" doesn't catch "Internal", and any match rules the posting out. Then **seniority**, from `level()`: a `level_top` word makes it "top", a `level_mid` word "mid". Then **each `[[track]]` in the order the file lists them**: the first whose `title` patterns or plain `titles`, each as one or many (`title_pattern()`), match takes the posting, so order matters when a title fits two role types. One with `needs_level` skips a title with no senior word, except in your area or a preferred city's, where one is taken when no role type takes the title as it is (`nearby_any_level` turns that off). A remote posting is taken without the senior word too, when it asks for the words under `keywords` that give at least 0.6 of the most points they can (`NO_LEVEL_SHARE`), 24 of 40 with enough of them listed. A role type with `local_only` takes only postings in your area. A role type with `industries` takes only postings in those industries, judged as preferred industries are (below). Since a board's listing often has no description until Pyrite fetches it, [`discover.py`](../tools/pyrite/discover.py) `_is_candidate()` treats such a role type as matching for now, so the description is fetched and the industry judged from it.

**Near home, a title no role type takes can still pass on its words.** `other_title()` keeps a posting in your area when it asks for `keywords` that give at least 0.3 of the most points they can (`OTHER_TITLE_SHARE`), 12 of 40, unless an `exclude_titles` word matches or `nearby_any_title = false`. It scores nothing for its title, says **no role type for this title, kept near home for what it asks for +0**, and has the role type **Other titles near you**. `min_score` counts it as if its title were one of yours, or it could never reach it, so it scores less than a role type's posting that asks for the same. Since that role type holds any kind of job, its pay and how rare it is aren't compared with the others there. With `nearby_any_level = false` it needs a senior word as well, and a remote posting always does.

A posting you added yourself is never dropped for its title: it scores nothing for that part, says **no role type for this title +0**, and gets the role type **Added by you**.

## The place, in brief

`classify_location()` sorts a posting into **local** (a place or pattern under `[location]`, the area of one of those places, or within `radius_miles` of home), **remote**, **unknown** (no place, or one that leaves it open, as "3 locations" does, or your town or one in your area with no state) or **out**. How names, states, countries and miles are read is in [Reading a place](inside-discovery.md#reading-a-place). Four exceptions keep an "out" posting:

- **An industry kept anywhere.** `kept_anywhere()` keeps a job elsewhere in your country when an industry marked `anywhere = true` lists its employer, or a term is in the employer's name or the title. Description mentions don't count: moving is a lot to ask of a passing mention, and a listing has no description until it's judged worth fetching. A job abroad stays dropped, also when the board gives only the town: "Hamburg" and "Haifa" are read by the same list the deadlines use (`deadline._TOWNS_ABROAD`). A town as well known in the US, such as Dublin or Paris (`_TOWNS_BOTH`), is kept with the flag **May be abroad**, unless the posting's pay or link is another country's, or it asks for the right to work in that town's own, as "right to work in Ireland" does (`may_be_abroad()`, #881).
- **A preferred city.** `kept_for_city()` keeps one in a `[promote]` city's area, when the city is written with its state or a pattern, and `evaluate()` holds it to `moving_score()`: `relocate_min_score`, or `min_score` and 10 more.
- **You'll relocate.** `accept_relocation` keeps an onsite job anywhere, with the 3 points an unknown place has.
- **A posting you added.** It says **outside your area +0**.

All four get the location kind `elsewhere` and the flag **Outside your area**, and all but relocation get no points for the place, "so a local or remote role of the same kind still ranks above it", as the comment in `evaluate()` puts it.

A remote job its board files under a country that would be out for you, as "Remote (India)" does for someone in the US, scores 3 points for its place rather than 10, unless its title or text speaks of the US or of working from anywhere (`_SPEAKS_OF_US`): a state, a US time zone, pay in USD. The 7 points don't count against `min_score`, so it's kept wherever a plain "Remote" would be.

## The filter score

`evaluate()` adds up four parts, each a constant at the top of [`score.py`](../tools/pyrite/score.py), then takes off the flags:

| Part | Points |
|---|---|
| A role type matched the title | `TITLE_POINTS`, 25 |
| Seniority (`LEVEL_POINTS`) | 10 for a `level_top` word, 5 for `level_mid` |
| Place (`PLACE_POINTS`) | 15 local, 10 remote, 3 unknown, 0 elsewhere |
| Skills | each `keywords` pattern found in the title or description adds its weight once, up to `KEYWORD_CAP`, 40 |
| Flags | each `flags` pattern found takes off its penalty, or adds it when it's below 0, and adds its label. A name such as `@clearance` stands for a family of wordings in [`phrases.py`](../tools/pyrite/phrases.py) |

The total is held between 0 and 100, and under `min_score` a board's posting is dropped. The reasons are kept in words, such as `local +15` or `asks for what you listed +40: embedded, firmware, c++`, which the job panel's Overview shows under **Why it ranks here**, on its **Score** line. That one is the posting asking for keywords you listed, not skills on your record, which is Fit's business, so it doesn't say skills; a reason stored as `skills +40: ...` by an older version is shown in these words, and so is `no track for this title +0`, which is now `no role type for this title +0` (`score.said_now()`). It names the posting's own words, not the pattern: `_matched_words()` widens a match to whole words, so a pattern `pid` written without word boundaries shows as "rapid" when it catches that, and the mistake is easy to spot. There, and only there, a keyword whose pattern, and whose words made singular or plural, find nothing in what `facts.md` holds as true (outside **Do not use**, **Unsupported**, the contact details and **Confirmed lines**) is listed after them, as in `not found as written in your fact bank: manage a team` (`stretch.marked_reasons()`): its points stay, since the Score is what you asked for, but it's plain which of them your record doesn't back.

The code doesn't explain the particular numbers, but it guards against a limit nothing can reach: `reach()` works out the least and most a matching posting can score, and `pyrite doctor` holds that against `min_score`. That came from blank workspaces, which have no skill points, where the example's limits of 40 and 55 dropped a remote posting with exactly the title asked for. And since one bad pattern in `search.toml` would fail every posting, which looks like every board failing, `check_patterns()` stops a board check or rescore before it reads anything and names the setting.

## What drops, what moves, what marks

| Check | Effect |
|---|---|
| Title, place, `min_score` | Dropped |
| Not an opening, firm deadline gone | Dropped with its text, and listed on **Sources** with the sentence and **Keep it** (#775) |
| `[scoring]` flags | Lower the score, or raise it with points below 0, or only mark at 0; can be made a dealbreaker |
| Age, reposts, preferred city or industry, in your area, pay, rarity, outside your area, turned down before | Move the priority |
| Possible ghost, listing not rechecked, may be a repost, asks the impossible | Marked only |
| Dealbreakers | Held back from runs, never dropped |

What drops a posting is either your own filter or the posting saying in its own words that it isn't an opening. Everything else is an inference from dates, other postings or a comparison, and inferences can be wrong, so they move or mark a posting and leave it on your list.

## Priority: age, reposts and preferences

**Age.** Points come from `age_points` under `[freshness]`, rows of `[days, points]`; the example's are `[[3, 30], [7, 20], [14, 10], [30, 0], [90, -10]]`, with `older_points = -20` beyond. Age counts from the **earliest date on record**, `first_posted_at`, so a repost can't make an old job look new. A board can move a date forward unseen, so for a board's listing the day a board check first found it is a floor, though not when there's no date at all, since the day it was found says nothing about how new it was then.

**Reposts.** Each repost costs `repost_penalty` and each re-date `redate_penalty`, together at most `max_penalty`. What counts as a repost is decided by the board check once every board is read: see [One job, however many listings](inside-discovery.md#one-job-however-many-listings).

**Preferred cities and industries.** `promotion()` adds `city_points` for a city under `[promote]` in the location and `industry_points` for an industry the posting is in. Each list counts once, at its best match, "so a posting naming five preferred cities doesn't outrank one naming the right one". It names one city, the one `_city_that_counts()` picks among those with the most points; the others go in `promoted_too`, which only Settings' counts read (#864). Postings have no industry field, so `_in_industry()` looks for the employer under `companies`, a term in the employer's name or the title, or the terms at least `mentions_needed` times (3 unless set) in the description. One mention isn't enough: "customers in automotive and aerospace" doesn't make an automotive job. Promotion never raises the score, so it can't lift one over `tailor_min_score`.

`signals.apply()` then adds the points below and their reasons, which the **Priority** line under **Why it ranks here** shows.

## Ghost jobs: flagged, not hidden

`freshness()` marks a **possible ghost** when any of these holds, with the example's numbers: it's `ghost_age_days` (90) old, or a dateless listing was first found that long ago; it's been reposted or re-dated `ghost_repost_count` (2) times; it's been reposted or re-dated once and is `ghost_age_if_reposted` (45) days old; or its own words call it an evergreen or pipeline role (`quality.evergreen()`).

The mark itself costs nothing, though age and reposts already have. In the README's words, it's "a reason for doubt while leaving the decision to you". Some employers keep real openings up all year, so hiding these would turn a guess from dates into a decision you never saw. Compare what is dropped: a "General Application" or "Talent Community", and a posting that says there's no open position (`not_an_opening()`). Those say so themselves. A scam's tells (`scam_signs()`) only mark a posting, with the sentence (`scam_sentence()`), since most on a company's own board are its warning about recruitment fraud, which no list of wordings tells apart from the asking. The plainest of those warnings are let off, only in text a board sent, which `discover.scam_signs()` tells by whether you added the job or pasted its text in, and if so whether a listing of it says the same word for word. Any other text is also read for the mail check's `CHAT_APPS` and `MONEY`. Each pattern was checked against thousands of real postings, so "evergreen content" or "building a talent pipeline" don't count.

**Listing not rechecked** (the latest full board check didn't see the listing) and **May be a repost** (a Workday link ending in `-1`) are marks of the same kind. To keep possible ghosts from being judged at all, `ghost_jobs = true` under `[dealbreakers]` holds them back: your choice, not the code's.

## Pay: reading it and comparing it

**Reading.** [`sources.py`](../tools/pyrite/sources.py) `find_comp()` finds the pay text and [`pay.py`](../tools/pyrite/pay.py) `parse()` turns the first range into a year's pay, once `said_once()` has written what follows both figures after the last alone ("186,400 USD - 291,300 USD" is "186,400 - 291,300 USD"), scaling `k` and `M` and converting by `PER_YEAR`: 2,080 hours, 260 days, 52 weeks or 12 months. The period is the one written beside the range, so "37.5 hours per week" after a salary doesn't make it weekly (#411), and a bare figure under 500 is hourly. The rest of the rules exist because a wrong number is worse than none:

- A top more than `MAX_SPREAD` (5) times the bottom isn't read, since one end is a typo.
- A range with no currency, or one not in `CODES`, isn't read: "unread is better than taken for dollars".
- Where the ranges are for places, as in "$70,000 - $80,000 in Texas and $95,000 - $115,000 in Wisconsin", the one for the posting's own place is read. Where none is said to be, as with a "Bay Area" and an "All other locations", or two zones, it's the lowest to the highest, never the first (`_for_place()`). A band for a level is read as one, whatever places it names.
- A year's pay of `MOST_PAY` (a million) or more in a dollar-sized currency is revenue or funding (#321), and `find_comp()` prefers a range named by words for pay over one about project values or cloud spend (#361).

**Comparing.** The yardstick is the position, not you. `judge()` compares the range's middle with the median middle of other postings like it (`_yardstick()`): same role type and level, then the whole role type, then every role type, taking the narrowest with `MIN_PEERS` (5). The posting is left out of its own group. Pay's `level()` reads "manager" in a Product or Program Manager's title as the role, not a rung, and compares entry-level titles only with each other, "since senior pay says nothing about what a junior role should pay". The peers come from every job in the database, in the `[pay]` currency.

A posting in your area is compared with the others there first, at its level and then in its role type (`NEAR`), since remote and big-city roles pay what their own market does. With fewer than five of those it's compared with postings everywhere, which can put it under the going rate but never make it too low to bother, so its place alone never keeps it from being judged (#757). `score.maybe_local()` gives the same to a posting that may be in your area: one that names your town, or one in your area, with no state, or no town at all, as "2 Locations" and your own state alone do. A posting that writes the town with another state isn't, whether as "Columbus, GA", "Columbus (Georgia)" or "Columbus GA" (`_states_said()`), and nor is a remote role. It earns no points for its place, and one kept only because you'd relocate is compared with every place, as before. The sentence under the pay says which postings it was compared with.

| Result | Rule | Priority |
|---|---|---|
| **Too low to bother** | Even the top is under `TOO_LOW` (75%) of the typical middle, at its own level, and near you for one near you | `points` × 3 off, and the daily run doesn't judge it unless you pick it |
| **Pays under the going rate** | The middle is under `LOW` (80%) | `points` off (5 unless set) |
| **Pays well above similar roles** | The middle is `HIGH` (1.4 times) or more | None: often a level above the title, a high-cost city or a typo |
| **Wide range** | The top is `WIDE` (1.8 times) the bottom or more | None: it spans levels |
| **Paid in** another currency | Not the `[pay]` currency | None, not compared |

Too low needs a comparison at the posting's own level because it's the one result that keeps Claude from judging it; a whole role type mixes levels. It's only as good as the postings your filters kept.

## Moving for it: take-home and cost of living

A job that would make you move gets a separate comparison, [`relocate.py`](../tools/pyrite/relocate.py) `for_job()`, shown as **Moving for it** on its panel. It never touches score or priority. It gives the **break-even**, the pay there whose take-home, scaled by local prices, equals your take-home now (`taxes.solve_wages()`). Taxes come from a small model in [`taxes.py`](../tools/pyrite/taxes.py), wages only with the standard deduction, and prices from BEA's Regional Price Parities ([`prices.py`](../tools/pyrite/prices.py)), downloaded on first use into `data/prices/rpp.json`. What's estimated is said beside the result. [Moving for a job](dashboard.md#moving-for-a-job) has the rest.

## Rarity, distance and past rejections

- **Rare near you** (`signals.rarity()`): a local posting in a role type with at most `rare_max` (2) other local postings first seen in `RARE_DAYS` (90) earns `rare_points` (5), since there may not be another soon. Remote roles never count, as they compete with the whole country, and it waits until Pyrite has watched boards for `RARE_WATCHED_DAYS` (30), long enough to know.
- **In your area** (`signals.near()`): a local posting earns `near_points` (15) until it's sent. It's worth one or two of the age steps, so it leads a remote posting of the same age and score without burying a much fresher one. That is also why points alone can't promise it a judging: see [What Claude adds](#what-claude-adds).
- **Outside your area** (`signals.elsewhere()`): a job you'd have to move for, whichever setting kept it, loses `elsewhere_penalty` (30), until Claude calls it a strong fit. A job you added never loses it.
- **Turned down here before** ([`outcomes.py`](../tools/pyrite/outcomes.py) `employer()`): an employer that turned you down before any interview in `turned_down_days` (180) costs its other openings `turned_down_penalty` (10) per rejection, two at most, since "a third says little the second didn't". A rejection after an interview, by the stage or by a round held (`interviews.interviewed()`), means the resume worked, so it doesn't count, and nor does a ghosted application. Nor does one that a sign of the employer's interest came with or after (`companies.unanswered()`).
- **Interest** ([`companies.py`](../tools/pyrite/companies.py)): a sign that the employer is interested in you, logged for a day in the last year (`SIGN_LASTS`), and your own tick for it, each add `interest_points` (10) to its unsent jobs. Having applied there often lists it under **You're interested in** but adds nothing, or priority would feed on itself. Only the order changes.

## Skill age

[`skillage.py`](../tools/pyrite/skillage.py) reads each "N years" in a posting and the skill it's about, and checks it against [`skill_ages.toml`](../tools/pyrite/skill_ages.toml), when each technology became usable by anyone, plus any research in `data/skill-ages.json`. More years than the skill has existed is impossible (`Ask.impossible`): "8+ years building AI agents". It moves no points, but changes how the ask is read: it shows as **Asks the impossible** rather than your gap, a "check before applying" line that only restates it moves off **Before you apply** (`only_restates()`), and Claude is told the age of each skill under `YOUNG_YEARS` (15) when it judges and tailors. Dates are the earliest fair ones and nothing is rounded in the posting's favour, so only a plainly impossible ask is called one.

## Dealbreakers

[`dealbreakers.py`](../tools/pyrite/dealbreakers.py) `check()` runs on a job already ranked, since some rules read what ranking worked out: age, the ghost mark, the top of the pay range, flags. A job with a dealbreaker isn't judged, tailored or offered as a new listing unless you pick it. It's never dropped, and its score doesn't change. The docstring's reason: it stays in Prospects marked **Dealbreaker** with why, "so a rule that catches too much is easy to see and to undo". The same `check()` drives the Settings preview of what a change would hold back (`preview()`).

## What Claude adds

Everything above is plain code: the same posting and settings give the same answer. Claude comes in after it. [`pipeline.py`](../tools/pyrite/pipeline.py) `queue()` leaves out postings past a firm deadline, too low to bother, or with a dealbreaker, unless you picked them (or, for pay and deadlines, added them yourself), sorts the rest by your picks, then postings you added, then deadlines within `decide_days`, then the best in your area, then priority, and takes `triage_per_day`. The ones in your area get up to half the places (`judging_line()`): a floor, never a cap, with unused places going back, since a day-old remote posting gains 30 for its age and twenty of those would otherwise leave every older local one unread (#756). A job outside your area (`location_kind` "elsewhere") goes ahead for its deadline only of others outside it (`_far_deadlines()`), and `far_places()` gives one or two a place in each run, since their priority only falls as they wait (#848): close matches first, then the best scores. [`moving.py`](../tools/pyrite/moving.py) `worth_moving()` says which are close, since most far jobs reach the cap on points for `keywords` and tie. It counts those points past the cap, and wants 0.9 of it, or 0.6 for a role type that needs no senior word. Once a job is judged, a strong or good fit stands for the points, and a stretch or a skip is never close. It also wants the senior word such a role type asks for, none of your penalized flags, and a posting that doesn't ask for local people or refuse to pay for a move. It's worked out as it's shown, never stored, and drops nothing. Claude judges each against `facts.md` and `run-notes.md` ([`triage.md`](../tools/pyrite/triage.md)) and answers strong, good, stretch or skip, with one sentence.

It's also given Pyrite's markings, worded by the code rather than the board ([`known.py`](../tools/pyrite/known.py) `markings()`): the ghost mark, scam signs, pay, rarity, distance, skill ages, and the gaps named by recent applications that were turned down. Weighing a posting against those gaps is left to Claude because, as `outcomes.py` says, it "is a judgment of what it means": with a handful of rejections, the words they share most are boilerplate.

The verdict's reach is narrow. Skip passes the job; anything else moves it to Being tailored; strong lifts the outside-your-area penalty; and `tailor_line()` writes your picks first, the latest ahead, then postings you added, then deadlines within `decide_days` (a far job's only past others outside your area), then strong before good, then by priority, with stretch fits and anything under `tailor_min_score` after all of those (`written_last()`). The verdict never changes the score, so the code's floor holds whatever Claude thinks. [How Claude runs work](inside-claude-runs.md) and [What the daily run judges and tailors](schedule.md#what-the-daily-run-judges-and-tailors) have the rest.

## When scores are worked out again

A stored score goes stale when the scoring code changes or the settings it reads change. The `meta` table records both, and `discover.rescore_if_outdated()` checks them at the start of every board check, before any board is read, so a new listing of a prospect it leaves out is judged by its own place.

- **`score.VERSION`** is raised by any change to what `evaluate()`, `quality.rejection()` or `gate()` returns for a stored posting. Changes to `freshness()`, `promotion()` and signals don't need it, since they're worked out on every load. It came from #27: an update's scoring fixes reached old postings only after a manual `pyrite rescore`, nothing said one was due, and in one workspace a later rescore dropped 2 of 69 prospects. Its line says why it was last raised, so two branches that both raise it conflict when they merge instead of sharing one number (#831).
- **`settings_key()`** fingerprints the settings `evaluate()` reads: places, role types, `[scoring]`, the industries that let a role type or place through, and `min_score`. `[freshness]`, city points and dealbreakers aren't in it, so changing them drops nothing.

`rescore()` then scores every prospect still new from a board again. One that still passes gets its new score and reasons. One that doesn't is left out, unless you've acted on it (`acted_on()`: a note, a pick, a verdict, a status of your own, or adding it yourself): then it stays, with its new score. It's never deleted (#815): its status becomes `passed`, `jobs.left_out` has the reason, which tells it from one you passed on, and its timeline gets a `left_out` line. A later rescore that takes it puts it back. `set_status()` clears `left_out`, so any status you set makes it yours. Postings you added are rescored and never left out; jobs past new keep the score they were decided on, and one that becomes a prospect again is scored as it does (`score_returned()`, #809): one you brought back stays, and one its board did follows the rules. Two things are left alone on purpose: a prospect that fails only for a town that can't be measured while the Census list of places is missing, since by name alone a nearby town would be left out; and the deadline gate, since a rescore mustn't leave out a job for a date, so the sweep passes on those instead and their record stays.

The database can't be regenerated, so a board check's rescore first copies `data/pyrite.db` into `data/backups/` (`copy_first()`), or waits for the next board check if it can't. **Rescore now** on the Profile tab and `pyrite rescore` both go through `tasks.rescore()`, which backs up first too, is refused while any run is going, since it could leave out a prospect the run is working on (#104), and is a run itself while it works. Its preview uses the same `discover.judge()` on the same best listing, so what it shows is what happens. Postings dropped before a settings change are re-read by the next board check through `_let_in_again()`.

## A worked example

One fictional posting, scored with the example workspace's `search.toml` on December 13, 2026. Globex Automation posts **Senior Firmware Engineer, Motion Control** in **Sunnydale, WI** on December 9. It asks for embedded firmware in C++ for the motion control boards in a robot arm, PID loops, sensor and actuator bring-up, simulation tests in Python, cross-functional work, "5+ years of embedded C++ experience" and "5+ years with the Matter protocol", and says "The base salary range for this role is $120,000 - $140,000 per year."

**Title and place.** No `exclude_titles` word matches. "Senior" is `level_mid`. The first matching role type is "Embedded, controls and simulation", which needs a senior word and has one. "Sunnydale, WI" matches `, WI\b` under `local_exact`: local.

**Score.**

```text
Embedded, controls and simulation title +25
seniority +5
local +15
asks for what you listed +40: embedded, firmware, simulation, pid, c++, python, robot, motion control
= 85
```

The ten keywords found add up to 41 (sensor and cross-functional too, since the reason names only the first eight), and the cap holds them to 40. No flag matches. 85 clears `min_score` (40) and `tailor_min_score` (55), and with no deadline it's stored.

**Priority.** Suppose Pyrite has watched boards for 60 days, has seen five other senior postings in the role type with middles of $150k, $160k, $170k, $175k and $190k, and no other local one in 90 days.

```text
Score 85
Posted 4 days ago +20
Preferred city Sunnydale +10
Pay $120k-$140k -5
Rare near you, no other Embedded, controls and simulation roles near you in 90 days +5
In your area +15
= priority 130
```

The middle, $130k, is 76% of the $170k median, under 80%: **Pays under the going rate**. The top, $140k, isn't under 75% of $170k, so it isn't too low to bother and will be judged. Robotics, a preferred industry, adds nothing: "robot" appears once, under `mentions_needed`. It's **New**.

**Marks.** The table dates Matter from October 2022, about 4.2 years back, so "5+ years" is **Asks the impossible**, and Claude is told so. "4+ years" would have passed. C++ isn't in the table, so its ask is left alone.

**As a ghost.** Had it been first posted on September 1 and since reposted once and re-dated once, the score would still be 85, but the priority before the signals would fall to 50: `Posted 103 days ago -20`, `Reposted 1, re-dated 1 -25`, the city's +10. It would be marked **Possible ghost: listed for 103 days, reposted or re-dated 2 times** and stay on your list, and Claude would be told it's grounds for doubt, not a skip on its own. With `older_than_days = 45` under `[dealbreakers]`, it would be held back from the run and still visible in Prospects.

## What doesn't touch the order

[`demand.py`](../tools/pyrite/demand.py) judges each state for Outlook on Prospects, and [`wages.py`](../tools/pyrite/wages.py) what the work pays in each metro area against home, by the same reckoning as Moving for it. [`publicfile.py`](../tools/pyrite/publicfile.py) fetches and keeps the files both read. They move nothing either.

[`market.py`](../tools/pyrite/market.py), [`outlook.py`](../tools/pyrite/outlook.py), [`culture.py`](../tools/pyrite/culture.py) and [`coverage.py`](../tools/pyrite/coverage.py) serve the Industries tab, employer research and coverage by role, and move nothing.
