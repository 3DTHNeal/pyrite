### Fixed

- A name under **Do not use** run into a number or an underscore, as "SkyLift900" or "Bluebird2", is blocked as the name in every document, even if that spelling was approved as a term. Before, it was only a term to approve. Drafts that passed, and a checked AI usage review, are shown as checked by an older assay, so check them again (#482).
- The assay now warns when a draft uses a true percentage for something your fact bank doesn't, as "cutting test time by 40%" where your only 40% is belt overshoot, and quotes the fact. It's a warning under **Worth a look**, never a block, and a line that says the same thing in other words has none (#595).
