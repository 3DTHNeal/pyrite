### Fixed

- A closing date such as 05/01/2027 is read day first for a job in any city abroad whose place names its country, by code or by name ("Hamburg, DE", "Lyon, FR", "Utrecht, NL", "Remote - Germany"), not only for the few cities Pyrite knew. A code that is also a US state's, such as DE or IN, is read as the country when the posting pays in that country's money, or when the Census list has no town of that name in the state, and "Wilmington, DE" stays month first.
