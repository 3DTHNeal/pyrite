### Changed

- A blocked draft's verdict quotes each line once, with everything it's blocked for after it, such as "Blocked for: an unsupported claim, 70%, 62304, IEC", and the ways past it and their buttons right under. A line could be quoted five times, with the buttons off the screen.

### Fixed

- A blocked line is only said to disagree with a fact when both measure the same thing. "Cut test time 60%" was matched to a fact about overshoot on the test line, and the fact bank said to keep only one of the two.
- Saving a line from a blocked draft beside a fact it disagrees with asks first, since a draft could then use either number. **Save and go back to the job** then opens the job at its verdict, where it used to go on to the next setup section.
- A blocked cover letter you edited says **Refresh cover letter** would throw away your edit. It used to name **Refresh resume**, which would neither fix the letter nor lose the edit.
- **Check again** says what it found to a screen reader and moves focus to the verdict, as confirming a line does. It used to say nothing.
- **Review the blocked line** moves focus to the line and its question, not to **This line is honest**, the one button that lets a claim past the check.
