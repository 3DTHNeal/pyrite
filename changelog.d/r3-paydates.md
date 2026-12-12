### Fixed

- A closing date such as 05/01/2027 is read day first for a job in any city abroad whose place names its country, by code or by name ("Hamburg, DE", "Lyon, FR", "Utrecht, NL", "Remote - Germany"), not only for the few cities Pyrite knew. A code that is also a US state's, such as DE or IN, is read as the country when the posting pays in that country's money, or when the Census list has no town of that name in the state, and "Wilmington, DE" stays month first.
- A number just before a pay range, as in "Hours: 30 - 40 $25 - $30 per hour", "Pay grade 12 - 14 $85,000 - $105,000" or "Band 6 £35,392 - £42,618", is no longer read as the pay, on the job's panel or in Prospects' Pay column. The sign that opens a range doesn't also trail the number before it.
