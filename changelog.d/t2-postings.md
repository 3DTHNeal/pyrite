### Changed

- **Before you apply** quotes each flag that costs a job points or is a dealbreaker of yours, such as "Applicants must be U.S. persons", and Why it ranks here keeps only the points. A flag at 0 points is grey, not the blue of a preferred industry (#627).
- A blocked job's Overview gives its status as **Blocked by the fact check**, which opens Documents, not as Being tailored (#632).
- Settings › Dealbreakers no longer offers good news, such as Says it sponsors, as a reason to rule a job out (#639).

### Fixed

- **Says it sponsors** no longer marks a refusal, such as "We will not be able to sponsor visas" or "It is unlikely we will be able to sponsor a visa". It reads the whole sentence, and one that refuses, limits, doubts or asks isn't an offer. **No visa sponsorship** catches more refusals, such as "We are not willing to sponsor visas". Prospects are scored again at the next pan (#613).
- The dashboard loads as fast with hundreds of flagged postings as with none: each posting's flags are read once and kept until the posting or the flag changes (#617).
- A flag you add or change marks the postings you already have at once, those being tailored included, and as a dealbreaker it holds them back. Before, only prospects had it, and only after a rescore, so Settings said it held back nothing while a run would draft the job. Scores still change only with a rescore (#621).
