### Changed

- Saving a fact, approving a term or confirming a line takes under half the time it did with many drafts ready, and a blocked job you've opened once opens again at once: the fact check reads your sources once, not again for each document. No verdict changes (#792).

### Fixed

- A true line about your own employer isn't blocked for the words after its name. With "Ace Motion Corporation" on record, "9 years at Ace Motion on conveyor drives" and "at Ace Motion building conveyor drives" pass, as "at Ace Motion in motor firmware" did. A longer or different name still blocks, and the message quotes the one on your record that starts the same. A blocked draft passes once you press **Check again** (#860).
- A short form in capitals passes as a plural when your sources have it in the singular, and the other way: "PLCs" where they say you programmed a PLC or list it as a skill. A person's, a title's or a licence's still blocks: "one of two PEs" isn't "reported to the PE" (#860).
- A question on a form about a legal fact or a protected detail, such as work authorization, a non-compete, a conviction or a disability, or one that asks you to consent or swear to something, is never drafted: the panel leaves it to you and says it's a statement only you can make. Pyrite could show "I have never been convicted" as checked, with **Copy**, though nothing in your facts said so. Answers like that from before are hidden on the panel, the fill sheet, autofill and `pyrite answers`. What you've already sent stays as the record (#863).
