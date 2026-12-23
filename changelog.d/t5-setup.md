### Changed

- **Roles you want** opens with a role type ready to name when you have none. **Roles so far** and **What drafts lead with** moved under **Advanced**: a first title typed in Roles so far said Saved and set nothing.

### Fixed

- What you've typed in an add box on **Roles you want**, **Where you'll work**, **Off limits** and **AI usage review** is added when you leave the box or save. A first job title used to be refused and a skill dropped if you hadn't pressed **Add**. Patterns still wait for the button.
- A role type saved with no job title puts you in its title box, with the reason under it.
- A press on **Profile** gives a screen reader one short message. **Workspace and backup** and **Tools check** used to read out the whole page, and keeping a fact read the file's changes. **Back up now** keeps the keyboard on it.
- A posting whose place is only your town, such as "Boston", "Boston HQ" or "Greater Boston" when you said Boston, MA, is kept as a place Pyrite isn't sure of. It used to be dropped. The next board check reads again the ones left out for it.
- `pyrite seed` reads a `seed.toml` saved with a byte-order mark or doubled line endings, and says in a sentence what's wrong with one it can't read, before it imports any of it. A mark on your master resume or letter no longer makes `pyrite doctor` and **To do** say your name is missing from it.
