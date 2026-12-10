# Finding and ranking postings

[All of the guide](README.md)

Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`.

## Adding companies

The easy way is **Companies to watch** on the Profile tab: paste a careers page address, and it works out the Greenhouse, Lever, Ashby or Workday board behind it, and **Test** reads the board once to show it answers. [Companies to watch](profile.md#companies-to-watch) has the details. By hand, add a line under `[watch.*]` in `search.toml`, then run `pyrite sources` to confirm it responds. Employers with no public feed go under **Check by hand**, `[[manual_check]]` in the file, which lists them on the dashboard's Sources tab. Use **Add a posting** for anything you find yourself, such as on LinkedIn.

Paste the posting's link into **Add a posting** and Pyrite reads the page, then fills in the company, title, location and description boxes you've left empty. Check what it found before adding: a page that doesn't mark those up gives only its heading and its text, which can carry some of the site's own wording at the end. A page behind a sign-in, or one that only builds itself in the browser, can't be read, and the form says so: paste the description in yourself. Only public web addresses are read, never one on your own computer or network. `pyrite add --url` reads the link the same way when you give no `--description-file`. A link already tracked opens that job rather than adding it again. A company and title already tracked, at another link or none, asks first, since it may be the same job listed twice, which the next run would tailor a second time: **Open it** goes to the job you have, and **Add it anyway** adds this one as another opening, such as one in another place. `pyrite add` says the same and takes `--anyway`.

An application you've already sent, through a referral, a recruiter or a quick-apply button, or one from before Pyrite, goes in the same way with **Already applied** ticked. Give the day you applied and **What came of it**, from **Nothing yet** to **Rejected** or **An offer**, and it's added as sent on that day, with a follow-up reminder if it's still waiting, rather than as a prospect for the next run to tailor. It's the form's way of doing what `profile/seed.toml` and `pyrite seed` do. For a job Pyrite already has, **I applied without a draft** under **More** on its panel does the same ([The job panel](dashboard.md#the-job-panel)).

A posting you add is kept whatever the filters think, and still gets a score so you can see how it compares. Where a board's posting would be dropped, yours scores nothing for that part and says so under **Why it scored**: **no track for this title +0** when no `[[track]]` matches its title, and **outside your area +0** when `[location]` wouldn't accept its place, which also marks it **Outside your area**. `pyrite rescore` scores the postings you added again after you change `search.toml`.

## Going through prospects

**Tailor** and **Pass** sit on each row of Prospects, so a quick no doesn't need the panel. The panel's header shows the job's number, which the `pyrite` commands take, and while it's open the address ends in `#job-` and that number, so the link opens the same job again. In the job panel, **J** and **K** step through the list you opened it from, and on a job nothing has been written for yet, **T** tailors it and **P** passes, then the next one opens. A pass shows **Undo** for ten seconds, and a passed job that hadn't been sent offers **Undo pass**, which puts it back where it was. A ready draft is only passed with the button, never a key. The first time you open a prospect it's marked as looked at; the Prospects count says how many you haven't opened, and **Not looked at yet** filters to them. This browser remembers the filters you last used. While one leaves postings out, its box is outlined, the count says which filters are on, such as *1 of 4 postings, filtered by track*, and **Show all** clears them.

## Miles from home

Local can mean within so many miles of where you live, so the towns nearby needn't each be listed. Set `home`, a town and its state or a ZIP code, and `radius_miles` under `[location]`, or **Home and distance** under [Where you'll work](profile.md#where-youll-work):

```toml
[location]
home = "Springfield, IL"   # or a ZIP code, as "62701"
radius_miles = 25
```

A posting is then local when a place it lists, written with its state, as "Chatham, IL", "Chatham, Illinois" or "US-IL-Chatham", is within that many miles of home. Your places and patterns still count as they always have, so a town Pyrite can't find, or one a board writes without its state, is local only if you name it. The same goes for a neighborhood or a region, such as Silicon Valley, which isn't a place on the Census Bureau's list. New York City's boroughs are measured from the city's middle. A remote role open only to the state home is in, such as "Remote - IL", is open to you too.

Distances come from the Census Bureau's [Gazetteer files](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html), its list of every town and city in the US with the point at its middle, and of every ZIP code area for a home written as one. Pyrite downloads the list the first time both settings are set, about a megabyte, trims it to names and points and keeps it in the workspace's `data/places/`. Nothing about you is sent: the same file goes to whoever asks, and the miles are worked out on your computer. Until it's downloaded, places are judged by name alone, and the next pan tries again. Miles are as the crow flies between the Census Bureau's points, so a big city's far side can be a few miles nearer or farther, and the drive is usually longer.

Prospects shows each posting's miles beside its place, and a local card says **Local, 12 mi**. **Sort by nearest** puts the closest first, with remote roles and places Pyrite couldn't measure after them, and **Within** under **Filters** hides every posting not measured that close, remote roles included. **Show the filtered out** says why each is hidden: so many miles away, remote, or distance unknown. Like the other filters, it hides postings and never drops one.

## New listings, reposts and possible ghost jobs

Prospects, the to-do list and the daily run put the newest listings first, ahead of older ones with a similar score. **Priority** is the filter score plus points for age and for a preferred city or industry, minus a penalty for each repost, for a job outside your area and for an employer that turned you down. The weights are under `[freshness]` and `[promote]` in `search.toml`. Priority only changes the order, and the filter score still decides what's kept and tailored.

- **New:** posted in the last 7 days, never reposted, seen by the latest pan, and with nothing else on this list against it.
- **Reposted:** the same job came back under a new listing, or the same listing came back after being taken down. The same job in another city isn't a repost. Age keeps counting from the earliest date on record, so a repost doesn't look new again. A board can also move a date forward without a pan seeing it happen, so a listing is never younger than the day a pan first found it.
- **Re-dated:** a board moved a listing's posted date forward. Only Workday and Ashby are checked, since Greenhouse and Lever report the date a listing was created.
- **Possible ghost:** up 90 days or more, reposted or re-dated twice, or reposted and up 45 days or more. The posting's own words count too: "an evergreen role we keep open on an ongoing basis", or "a pipeline role". It's a prompt to look closer, not proof: some companies keep real openings up all year. A listing with no date that a pan first found 90 days ago or more counts as up that long.
- **Not rechecked:** the latest full pan didn't see the listing. Its board failed, you took the board off your watch list, or Workday didn't answer about it in time. It may be down.
- **Possible scam:** the posting asks you to pay a fee, to talk or interview over WhatsApp, Telegram, Signal or WeChat, or says it will send you a check. A posting that says it would never do these things is warning you about scams, so it doesn't count. Postings on a company's own board almost never do this; a posting you added yourself might. It also goes on the to-do list.
- **May be a repost:** a Workday link ending in `-1` or similar, which often means a requisition has more than one posting. It's a hint only and costs no priority.

**Only listings that look real**, under Show on Prospects, hides possible ghosts, scams and listings not rechecked. To keep possible ghosts from being judged and tailored at all, make them a [dealbreaker](#dealbreakers).

Some postings aren't openings at all, and a pan drops them as it drops a title or place you don't want: a "General Application", "Expression of Interest" or "Talent Community", or a posting that says it has no open position right now. So does a posting with a scam's tells. `pyrite rescore` drops ones already on your list that you haven't acted on. These checks were tried against about 9,000 postings from real boards, and ordinary phrases that share a word, such as "evergreen content", "building a talent pipeline" or "applications are reviewed on a rolling basis", don't count.

A board's first pan sets a baseline, so repost counts stay at zero until a later pan sees something come back.

Two postings count as one job only when their text nearly matches throughout, so openings that share a title and an "about us" paragraph stay separate. On Workday, two postings under the same requisition id with mostly the same title are one job too, since a repost there often comes back rewritten under the old id with `-1` added. Titles are compared with short forms spelled out, so "Sr. Firmware Engr" is "Senior Firmware Engineer". Workday's search returns only some of a site's postings, so each pan asks it directly about the tracked ones it left out. A posting is marked down only when Workday confirms it's gone, and one it confirms is still up isn't mistaken for a repost when the same job appears in another city.

## Pay, rarity and asks nobody could meet

Pyrite reads a few more things into each posting, in plain code, and shows them as tags on the card and under **What Pyrite read into it** in the job panel. Pay and rarity add to Priority; none of them change the filter score.

- **Pay.** The posting's range, read the way boards write it, with the period and currency written beside it, and turned into a year's pay, against what the position pays, not against what you'd take: the median middle of the ranges Pyrite has seen for other postings in the same track at the same level, widening to the whole track and then every track until there are five to compare with. The posting itself is never one of them. "Manager" in a Product, Program or Account Manager's title names the role, not a rung, and an entry-level title is compared only with other entry-level ones. When even the top of the range is under 75% of what postings at its own level pay, it's **Too low to bother**: it sinks in priority and the daily run doesn't spend Claude judging it unless you pick it. Against a whole track or every track, which mix levels, it can only be under the going rate. A middle under 80% is **Pays under the going rate**, and 1.4 times or more is **Pays well above similar roles**, which often means the job is a level above its title, a range set for a high-cost city, or a typo. A range whose top is more than 1.8 times its bottom is a **Wide range**, which spans levels. A range in another currency than `currency` under `[pay]` isn't compared.
- **Rare near you.** A local role in a track Pyrite has seen at most `rare_max` other local postings of (2 if unset) in 90 days earns `rare_points` under `[freshness]`. Remote roles never count, and it waits until Pyrite has been checking boards for 30 days. It only knows the boards you watch and the postings your filters kept.
- **Asks the impossible.** "8+ years building AI agents" can't be met, since LLM agents haven't existed that long. Pyrite reads each "N years" in a posting and the skill it's about, and checks it against when that skill became usable by anyone. An ask for more years than that is shown as an ask nobody could meet, not as your gap: a "check before applying" line from the notes that only restates it moves off **Before you apply**, and Claude is told when it judges and tailors the posting, along with how long each young skill has existed, so your experience is weighed against the skill's whole life. The dates are the earliest fair ones and nothing is rounded in the posting's favour, and the posting's own words are kept with each ask, since a sentence can name two skills. `pyrite skills` lists the skills Pyrite knows and their ages. With `research = true` under `[skills]`, the daily run has Claude look up the skills postings ask years of that Pyrite doesn't know, on the web and with the same source check as the industry outlook, keeping only dated answers whose source it found, in `data/skill-ages.json`. `pyrite skills --research` does that for the postings waiting now, and `pyrite skills "<skill>"` for one you name.

## Far-away jobs and past rejections

Two more things lower Priority, so the jobs worth your time come first. Neither changes the filter score, and both show under **Why its priority is**.

- **Outside your area.** A job kept only because its industry is kept anywhere loses `elsewhere_penalty` under `[freshness]` (30 if unset), so it ranks below local and remote roles of the same kind. Moving is a lot to ask, so such a job is worth seeing beside the ones near home only when it's close to perfect for you. Claude, judging it in the daily run, is told it's outside your area and gives it strong only if it is that close, and skip otherwise, unless your `run-notes.md` says you'd move for less. Once it's a strong fit, being far away costs it nothing. A preferred city still adds its points, so a city you'd gladly move to can make up most of the penalty. A job you added yourself never loses it.
- **Turned you down before.** An employer that turned you down before any interview, in the last `turned_down_days` (180 if unset), has already said no to your resume once. Its other openings lose `turned_down_penalty` under `[freshness]` (10 if unset) for each such rejection, counting two at most, and show the tag on the card. A rejection after an interview doesn't count, since your resume got you in, and nor does a ghosted application.

A rejection is evidence about your resume too, and the daily run uses it that way. Each application's `notes.md` lists the gaps its tailoring run found, and a rejection that came before any interview most likely came from a screen on one of them. When Claude judges a posting, it's told which recent applications were turned down before an interview and what gaps their notes named, and which led to a reply or an interview despite theirs. A posting whose stated minimum repeats a gap that came before a rejection gets a lower verdict, with the gap named in its reason. This is Claude's judgment of what a posting asks rather than a word count, because with a handful of rejections, the words the turned-down postings share most are the employers' boilerplate about benefits and culture. If a gap keeps costing you and isn't true of you, answer it under [Gaps to answer](profile.md#gaps-to-answer) on the Profile tab, so drafts can say what you've done.

## Preferred cities and industries

Open **Settings** on the dashboard, then **Cities and industries**, to choose the cities and industries you want to see first. A match adds to Priority and shows as a teal tag on Prospects, whose **Preferred city or industry** filter lists only those postings. Open a job to see the points under **Why its priority is**.

The section has a panel for the points, one for cities and a card for each industry, and each has its own **Save**. A save writes only that panel's part, so an edit you haven't finished in another panel isn't saved with it. Industry cards stay closed until you open one, and show what's saved in a line.

In the Cities panel, start typing and the name box suggests places your own postings name, with how many postings each has. Beside each city it shows how many prospects the name matches right now, and how the job boards write the place, which is how you spot a city that shares its name with one in another state.

The section edits only `[promote]` in `search.toml`, which you can also edit by hand. A save rewrites that section and its comments, leaves the rest of the file alone, and keeps the earlier file in the Profile tab's History, where **Put back** restores it. Filters, the patterns under `[guard]` and allowed hosts can't be changed from Settings, because the dashboard has no login. The demo can't save settings.

- **Cities** match the posting's location, as a whole word. Add `match` if the name alone isn't enough, as when another state has a city with the same name.
- **Industries** have no field on a job board, so they're judged from the posting. It counts if the employer is under `companies`, a term is in the employer's name or the title, or the terms appear at least `mentions_needed` times in the description. One passing mention doesn't count, and terms need to be specific, since "medical" alone would catch most postings' benefits text.
- **Points** are `city_points` and `industry_points`, and any line can override them with `points`. Each list counts once, at its best match.
- **Tracks can be limited to industries.** A `[[track]]` with `industries = ["Robotics"]` matches only postings in those industries, judged the same way. Use it for a broad title, such as plain "software engineer", that you want only from the employers you care most about.
- **An industry can be kept anywhere.** Tick **Keep jobs outside your area** on its card, or write `anywhere = true`, and a job elsewhere in your country that the location filter would drop is kept when its employer is under `companies` or a term is in the employer's name or the title. Mentions in the description don't count for this, and a job abroad stays dropped. It gets no points for its place, loses priority until it's judged a strong fit (see [Far-away jobs and past rejections](#far-away-jobs-and-past-rejections)), shows **Outside your area**, and has its own choice in the Prospects location filter. Postings already dropped stay dropped until `pyrite discover --fresh`.
- **Skills it wants** are what an industry looks for. The section checks them against `facts.md`, skipping its "Do not use" and "Unsupported" sections, and shows what you have and what's missing. It's a word match to help you set the points, so it doesn't change the ranking or what a resume may claim. If a gap is true of you, add it to `facts.md` first.

Promotions change the order and nothing else. They raise no filter score, so a posting below `tailor_min_score` still won't be tailored, and they can't bring back a posting the filters dropped, except in an industry kept anywhere. To accept a new city at all, add it under `[location]` too. The daily run works through its limit in Priority order, so promoted postings do get read first.

Changes apply the next time the dashboard refreshes, and need no `rescore`.

## Dealbreakers

Open **Settings** on the dashboard, then **Dealbreakers**, to say what you'd rather not apply to. A job with a dealbreaker stays in Prospects, marked **Dealbreaker** with why, but the daily run doesn't judge or tailor it, **Tailor these now** leaves it out, and the to-do list doesn't offer it as a new listing or one closing soon. Picking the job overrides them all, with **Tailor** on Prospects, **Tailor a resume next** in its panel or **Tailor this one first** once it's being tailored: it's judged and written like any other pick, marked **Dealbreaker overridden**.

| Dealbreaker | Holds a job back when | In `[dealbreakers]` |
|---|---|---|
| **Possible ghost jobs** | It's marked **Possible ghost** ([above](#new-listings-reposts-and-possible-ghost-jobs)) | `ghost_jobs = true` |
| **Contract, temporary and part-time roles** | The title says contract, temporary, part-time, fixed-term, seasonal, freelance or interim, or the posting says so in its own words: "contract-to-hire", "a 6-month contract position", "Employment type: Part-time", "W2 only". A title such as "Contract Manager", and a posting that mentions "government contracts" or "full-time and part-time roles across the company", don't count | `contract = true` |
| **Posted more than this many days ago** | It's older than this, counted from the earliest date on record, so a repost doesn't make an old job new. A posting with no date isn't held back | `older_than_days` |
| **Pay under** | Even the top of its pay range is under this, a year, in your `[pay]` currency. A posting that gives no pay, or pays in another currency, isn't held back | `min_pay` |
| **Places** | Every place it lists is one of these, each matched as **Where you'll work** matches a place: "Springfield, IL" also takes "Springfield, Illinois", and isn't held back when the posting also lists "Remote - US" | `places` |
| **Employers** | Its employer's name has one of these as whole words, in any case: "Spacely" takes "Spacely Sprockets, Inc." | `companies` |
| **Words or phrases** | Its title or posting has one of these, whole and in any case, such as "on-call" or "commission only" | `words` |
| **Flags** | It has one of the flags under `[scoring]`, which otherwise only cost it points | `flags` |

**What these hold back now** under the rules lists the prospects and drafts they'd hold back as you change them, before you save, with each rule's count beside it. Dealbreakers change no score and drop nothing, so **Roles you want** and **Where you'll work** still decide what's kept, and they apply the next time the dashboard refreshes, with no `rescore`. A draft that's ready to send, and anything you've sent, is past them. **Without a dealbreaker** and **Held back by a dealbreaker**, under Show on Prospects, filter by them, the **Being tailored** page lists the drafts they hold back under **Left to you**, and `pyrite queue` names the jobs they hold back.

The section edits only `[dealbreakers]` in `search.toml`, a setting at a time, so the rest of the file and its comments stay as they were, and keeps the earlier file in the Profile tab's History. The demo can't save them, but shows what they'd hold back.

## Industries

The **Industries** tab shows how each industry under `[promote]` is doing where you live, in three parts.

- **In your search** is what Pyrite has seen: postings in the last 90 days that passed your filters and count as the industry (judged as under [Preferred cities and industries](#preferred-cities-and-industries)), how many are still listed, local against remote, the employers posting most, and what came of applying. Only postings Pyrite has seen count, so it's thin for the first weeks.
- **Official numbers** come from the BLS [Quarterly Census of Employment and Wages](https://www.bls.gov/cew/), which counts nearly every job from employers' unemployment insurance filings. For your metro area, your state and the country, it shows private-sector jobs, their change over a year, workplaces, average weekly pay against all private jobs in the same area, and concentration (above 1 means the industry is a bigger share of jobs there than nationally). It's solid but runs five to six months behind, and a metro area's industry detail comes out a quarter or two after a state's, so each row names its quarter. The BLS withholds a figure that would reveal one employer's numbers, and the tab says which codes were left out. US only.
- **Outlook** is written by Claude from a web search, when you click **Research with Claude**. It covers hiring and layoffs, investment, the employers nearby, headwinds and what it means for a job search, with every point linked to its source. Like the skill lookup, it's a Claude run with web access and nothing else: no files and no shell, and nothing about you beyond the industry, the area and the employers you listed. It starts in an empty folder, not your workspace, so the workspace's CLAUDE.md and git history, which name the employers you've applied to, aren't in the context of a run that can fetch any page. Employer research, the skill-age lookup and the local tax lookup start the same way. Plain code then keeps only the points whose sources are pages that run opened or its searches listed, matched on the whole address rather than a site's home page or a link some other page mentioned, and says how many it dropped. That can't prove a page says what a point claims, so open the source before relying on it. `pyrite outlook "<industry>"` does the same from the command line. It uses Sonnet unless `model` under `[market]` says otherwise.

To set it up, give each industry its codes on its card under Settings, in **Cities and industries**, under **Industry codes (NAICS)**, or as `naics = ["334413", "333242"]` in `search.toml`. Look codes up at [census.gov/naics](https://www.census.gov/naics/). Codes are broad, so pick the narrowest that fit, and don't list one inside another, since its jobs would count twice. Then name where you live:

```toml
[market]
state = "Wisconsin"    # the full name
metro = "Madison, WI"  # as the BLS writes it, without "MSA"
```

The numbers are read from data.bls.gov when the tab opens and kept in `data/market/`, then looked for again after a week. No key or account is needed.
