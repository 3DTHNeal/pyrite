### Changed

- A new workspace's **To do** starts with **Start with your resume**, which picks the file right there. On **Profile** that card comes first, with the page's one gold button.
- **Prospects** and **Pipeline** say what fills them when they're empty, instead of "No prospects match" and six empty boxes.
- After you pick a resume, a screen reader hears one line saying what was read, and the focus moves to the preview, rather than the whole resume being read aloud.
- While a new workspace is set up, **Profile** shows the sections a first draft needs, and folds the rest under **Optional, any time**, with a way to turn on Work search if you're claiming unemployment. **Save and continue** goes to the next section a draft needs, not through every optional one.

### Fixed

- A **Profile** section you haven't used, **Import facts** and **Interview me** included, says "optional" in grey, not "set" in green, and **Needs you** counts the same things as **Finish setup** on To do.
- Everything under **Needs you** has a button to its section, or says it's changed only in a file. The section that holds the cover letter too is now called **Master resume and letter**.
- With no workspace yet, the dashboard no longer asks GitHub for a newer Pyrite before you've answered whether it may. The demo never asks.
- **Pick a resume…** asks which name goes on your documents when the resume's differs from the one you gave Pyrite, such as with a middle initial, and writes the one you pick everywhere. It used to save, and then no draft could pass. A workspace already left that way is mended by saving **Name and contact**.
- A role with no place no longer shows an empty separator (`| |`) in the import's preview or on Profile.
