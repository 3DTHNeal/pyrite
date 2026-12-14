### Added

- `pyrite ai-usage gather` counts how you use AI from what you name under the new `[ai_usage]` table in `search.toml`: Claude Code's transcript folders, git repositories, and Pyrite's own record of its Claude runs. It writes `profile/ai-usage/evidence.md`, one figure to a line with where it came from: sessions, prompts typed, projects and dates; commits, the ones with an AI named as co-author, and dates; and Pyrite's runs by kind with their tokens and estimated cost. Nothing is read unless it's named, no prompt text, commit message or file is copied, and no model is involved.

### Changed

- The fact check uses the assay at 1.9.0, mirrored from upstream. A dotted name in backticks that reads as code, such as `Flask.run` or `parse(...)`, is no longer blocked as a web address the sources don't write, while one that ends like a site's address, such as `other.com`, still is. "Half of the users" is a claim that needs a source, as "half the users" was, and evidence giving either supports both. A draft that passed before is flagged as passed by an older checker until it's checked again.
- `tools/drillcore` carries Drillcore's own package, mirrored from upstream with the assay it's built on, so Pyrite can use its checks, such as reading Claude Code's transcripts, without a second install. Like `tools/assay`, it's never edited here: a test fails on any edit.
