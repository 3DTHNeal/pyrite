### 2026-12-23 a section importing another

- **Symptom:** `test_steps` failed the full run: `my_roles.py imports from sections.roles`.
- **Cause:** My roles needed what Roles you want reads from the run notes, and that reader sat in a section rather than in the core.
- **Rule:** Imports only run downward: what two sections share moves to the core (now `emphasis.py`) before the second uses it.
