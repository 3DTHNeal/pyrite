### Fixed

- A job you added by hand is linked to the board's listing in its own town, not to the first listing of the same title in another city, which then came back as a prospect to judge and tailor again and could take the job down with it.
- A second listing of a job while the first is still up, on the same board or another, is no longer counted as a repost, which cost it priority and its **New** tag.
- If the Census list that measures miles from home can't be downloaded, postings left out for their place meanwhile are read again once it's here, and a rescore meanwhile no longer drops nearby prospects it can't measure.
- Pay in euros and pounds, and dollar pay written as "$8,000 - $10,000 per month", "$100000 - $150000" or "$45/hr - $60/hr", is read from a posting's text, so `[pay] currency` and `min_pay` work on the boards that write it so. Lever's pay in another currency is shown in it, not with a dollar sign.
