### Added

- **Work with my agent** on Profile › Gaps to answer: a chat that asks what you've done about several gaps at once and proposes how big each still is. A fact it proposes has to rest on your own words, and nothing is saved until you accept it and save. See [Work with my agent](docs/profile.md#work-with-my-agent) (#857).
- Several gaps can be sized at once: select them, choose a size, and press **Set** (#856).
- `pyrite gaps answer` takes `--talk-past`, `--partial` and `--na`, with `--fact` and `--note` (#856).

### Changed

- **Gaps to answer** says how big each gap still is, in place of yes or no. A new one waits in **Triage** until you call it closed, one you can talk past, partial or complete, or **N/A** when it isn't a real gap. One list shows them all, with a chip for each size, and any answer can be edited. Answers you've already given keep their meaning: a yes is **Closed**, a no is a **Complete gap**, and one you stopped asking about is **N/A** (#856).

### Fixed

- **Work with my agent** takes a fact only from what you say you did. A wish, a plan or a denial, such as "I wish I had run one", is left out with why, and wording that could be read either way is marked. **Accept all** takes sizes and notes, and leaves each new fact for you to accept by itself (#886).
- **Work with my agent** folds away the gaps only one application raised, so the list opens on the ones that keep coming up (#886).
- Import facts and Interview me mark a line with "Check this one" when your words only wish for it, plan it or ask about it, such as "I wish I had led the migration" (#886).
- A gap keeps the answer you gave it. One answered no could show as **Closed**, from an older yes to another gap with similar words, and two gaps both called "Domain" could swap answers when a new application raised a third (#856).
