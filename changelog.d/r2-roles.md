### Fixed

- After the company's name or yours changes, **Check again**, **Draft again** and `pyrite finish` build the documents under the new name and move the old ones into the folder's `superseded/`, rather than blocking every draft until you delete them. A document under an old name no longer uses up Claude's tries, `pyrite check <folder>` by path no longer calls every built document old, and a job you've applied to is never told to delete what it sent.
