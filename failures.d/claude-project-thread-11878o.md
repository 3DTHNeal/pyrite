### 2027-01-01 a limit never run over the whole list

- **Symptom:** in review, every San Francisco job fell off the map sized by jobs, under "outside the states". The Census Bureau's point for the city is at sea, 30 km from the shore, and a town counted as on the shore only within 25.
- **Cause:** the 25 km was chosen by eye and tried on a handful of towns. Run over all 31,519, it would have shown the one that failed.
- **Rule:** "Measure a filter before keeping it" covers it: a distance that leaves a place out is a filter.

### 2027-01-01 words about figures written from memory of them

- **Symptom:** the map's note called its table "the largest places" when larger ones weren't in it, said the sizes were within a tenth when only the city areas' were, and gave Alaska's and Hawaii's jobs without the counties that aren't published.
- **Cause:** the words were written from what the figures were meant to be, and the test held the words, not what they claim.
- **Rule:** "Generated figures" covers it, if a sentence that says how good a figure is counts as one.

### 2027-01-01 a mark that moved with each redraw

- **Symptom:** hands-on testing saw home, and a job in the home town, climb off the map 11 pixels each time the page drew itself again.
- **Cause:** the new view hands back kept points to code that had always been given fresh ones and changes them in place. Every test drew the map once.
- **Rule:** proposed, **draw it twice**: a view the page redraws by itself has a test that draws it several times and finds it the same.

### 2027-01-01 a test that failed when the second turned

- **Symptom:** one CI cell failed on `test_asks`, which passed in the others and when run again: two postings came back in the other order.
- **Cause:** the test added them one after the other, each stamped with the second it was added in, and the page lists the newest first. They swap when the second turns between them.
- **Rule:** the injected clock covers it: rows whose order a test holds are given their times.
