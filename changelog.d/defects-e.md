### Changed

- **Ask GitHub for a newer Pyrite**, **Install updates automatically** and the research of skills count as off when `search.toml` has something other than `true` or `false` for them. `check_updates = "false"`, in quotes, went on asking GitHub.
- A setting in `search.toml` that isn't what it should be, such as `quiet_days = 0` or `cover_letters = "no"`, is named by `pyrite doctor`, on Profile and under **Finish setup** on To do, with what Pyrite does meanwhile: a number outside its range is used as written, one it can't use gives way to its default, and a switch counts as on or off. Nothing stops for one.

### Fixed

- With `facts.md` or another file a draft is judged by saved in an encoding other than UTF-8, or damaged, the dashboard and your job pages still open. With `search.toml` it's only Profile and its Workspace that do, and Profile says what to fix. To do names the file, `pyrite doctor` says where its earlier copies are, no draft is one to send, and **Put back** under Workspace still works. Until the file reads, every Claude run that rests on your facts is refused.
- **Refresh resume** with `facts.md` unreadable stops before it asks Claude, so it no longer uses your plan for a draft that can't be checked.
- A line missing from `[run]` or `[freshness]` in `search.toml`, or the whole heading, no longer stops the dashboard: Pyrite uses the number a new workspace starts with, such as 25 for `min_score` and `tailor_min_score`, and says so. A value that broke one part of it, such as `tailor_per_day = 2.5` or `lookback_days = "five"`, is named and its default used. Under `[promote]`, a city's `match` or an industry's term that isn't a pattern no longer stops every board check: it's left out, the city counts by its name, and the finding opens **Cities and industries** in Settings, where it's mended. An industry or a skill under `wants` with no name, and points that aren't whole, are named and left out too, and **Cities and industries** won't save over one it can't show. With no `[scoring]` heading the dashboard opens and says so, and no board check runs until it's back.
- With `approved_sources`, `heading_source` or `unsupported` missing under `[guard]`, or a pattern there that can't be read, the dashboard and Profile open and name the setting, where they stopped. Until it's put right no draft shows as ready to send, nothing is checked, and no Claude run starts that rests on it.
- A job that can't be opened says why, wherever you opened it from. Clicking one on the board or on To do did nothing.
- A job whose `notes.md` isn't UTF-8 opens, with its notes marked and shown as far as they read, and no rewrite saves over them.
- A fault in drawing the page is no longer called a server that can't be reached.
