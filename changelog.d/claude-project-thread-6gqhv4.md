### Added

- **Never these titles** in Roles you want offers common exclusions as groups to tick, such as *Not sales or marketing* or *Not healthcare*, during setup and after it.
- A title you add that **Never these titles** would drop, and a title **Try a title** says is never kept, now come with a button that takes the word dropping it off the list there and then.
- **Your prospects** in Roles you want and Where you'll work shows a few of the postings the boards listed that the filters left out for their titles or places, and which of them the change you're making would let in. A posting left out is now kept with its company, title and place to make this possible.
- **Score limits** in Roles you want sets the least a board check keeps and the score under which a draft goes last (`min_score` and `tailor_min_score`), which could be changed only in `search.toml`. Needs you now points there when the first is out of reach.
- Settings › Dashboard sets how long a sent job's posting can be down before it counts as ghosted (`ghost_after_down_days`), and Settings › Daily run turns on looking up how long a skill has existed (`research` under `[skills]`). Both could be changed only in `search.toml`.

### Removed

- The **Facts** tab. Editing `facts.md` and `approved-terms.txt` as text is now **Advanced: edit as text** at the foot of Achievements and of Skills and terms on the Profile tab, and an old link to the Facts tab opens Achievements.
