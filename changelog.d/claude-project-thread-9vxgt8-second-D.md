### Fixed

- Work search no longer counts an interview set for later on the day its job closed, or for after you took an offer, and **Reopen** doesn't put one that was called off back onto a past week. The tab names each one it leaves out. Some past weeks may count one fewer than before.
- An interview that was called off is no longer a company's last contact, and the applications spreadsheet no longer says you withdrew *after an interview* that was never held.
- **Use this rule** on Work search keeps what you had set where the lookup couldn't tell, and says so, as `pyrite worksearch rules --use` does. A rule you change by hand no longer names the state's page as its source.
- `pyrite seed` no longer leaves out an application without a word: one for the same title in another place is added, one on a job Pyrite already had is recorded as applied there, and one with a day still to come is refused by name.
