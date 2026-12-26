### Fixed

- **Gaps to answer** keeps you there after a save during setup while its chat has a message you haven't sent or a proposal you haven't decided on, and the page asks before a reload that would lose the chat (#886).
- A complete gap goes under "Unsupported" by its plain, whole name. A long one could stop in the middle of a word (#886).
- **Import facts**, **Interview me** and the gaps chat mark a line that claims work from a sentence about people you were only near, such as "I sat next to the firmware team", so **Accept all** leaves it to you (#886).
- When a section can't be saved because its file changed since you opened it, or a value in it is refused, the line at the foot of the page says why. Your edit stays (#841).
- "Chicago, IL" and "Chicago, Illinois" can't both be preferred cities, since they're one (#841).
- "C++ intern" or "engineer (contract)" left in a box on **Roles you want** is kept as words when you leave, and matches titles that have them. Something that's clearly a pattern keeps you on the section and says to press **Add** or clear the box (#724).
- Removing a job from **Work history** no longer takes another job at the same employer out of your master resume, when that one has another title and no dates. A note says the resume doesn't show which heading is which (#850).
- An employer in `facts.md` with dates and no role that reads can be given one. It failed with "min() iterable argument is empty" (#850).
- Employer research and an industry's outlook say when points were left out for want of room, rather than that their sources never came up in the search (#850).
