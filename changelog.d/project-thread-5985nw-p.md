### Fixed

- Work history puts the jobs in a master resume under `## Experience` when they're under a heading such as "Professional Experience" or "EXPERIENCE". Every draft made from it was blocked for having no Experience section, and nothing on the page could change that.
- Importing a resume says under "Check these lines" when it had to guess which of two names is the employer, or whether a name after a title is a team or another employer.
- A job at two places, such as "Akron, OH, then Duluth, MN", is imported with both. The first was dropped, or the second became an employer.
- When an update was cut off and the code can't be put right yet, as when git can't be found, Pyrite says why and starts all the same if its code loads. If it doesn't load, the message says how to get Pyrite again without losing anything.
- An update that brings a folder where you have a file of your own says which file, not "Aborting".
- A daily run in a workspace whose master resume and letter are still empty isn't told to start from them.
