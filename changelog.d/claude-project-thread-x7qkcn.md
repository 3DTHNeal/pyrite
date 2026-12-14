### Changed

- The fact check uses the assay at 1.9.0, mirrored from upstream. A dotted name in backticks that reads as code, such as `Flask.run` or `parse(...)`, is no longer blocked as a web address the sources don't write, while one that ends like a site's address, such as `other.com`, still is. "Half of the users" is a claim that needs a source, as "half the users" was, and evidence giving either supports both. A draft that passed before is flagged as passed by an older checker until it's checked again.
- `tools/drillcore` carries Drillcore's own package, mirrored from upstream with the assay it's built on, so Pyrite can use its checks, such as reading Claude Code's transcripts, without a second install. Like `tools/assay`, it's never edited here: a test fails on any edit.
