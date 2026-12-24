### Changed

- `pyrite worksearch export` never writes over a file that's there, or into Pyrite's folder or your workspace's own, as `pyrite export` doesn't. A script that saved to the same name each week needs a new name each time.

### Fixed

- The work search record saved as a spreadsheet has every week with an activity, back to the first. It left out weeks before your claim, or older than the last eight with no claim set, without saying so.
- Web research no longer counts a page Claude asked for but couldn't open as a source. This covers employer research, industry outlooks, local taxes, the work search rule and skill ages.
- Every point, tax or rule kept from web research now has at least one of its sources listed. Before, a source past the 40th was left off the list and what cited it stayed.
