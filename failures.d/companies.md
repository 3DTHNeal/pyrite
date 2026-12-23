### 2026-12-23 a key built for matching became the key of what someone said

- **Symptom:** a sign logged on one employer marked another as interested too, "北京科技 Group" and "上海集团 Group" both being "group", and "Nestlé" wasn't "Nestle" (found in review).
- **Cause:** `company_key` had dropped every letter outside a to z since it was written, which cost little while it only counted applications. The new tables stored it as a primary key.
- **Rule:** proposed, "A stored key is a contract": before a derived key is stored, test it with names that must match and names that mustn't, since changing it later takes a migration.

### 2026-12-23 what was on show was worked out again under the reader

- **Symptom:** removing a company's last sign put another company's page in its place, with focus on that one's Remove, so a second Enter took off its sign too (found in review and QA).
- **Cause:** the page showed "the first in the list" when nothing was picked or what was picked had gone, so any change to the list changed the page.
- **Rule:** proposed, "What's on show stays": once a page has shown someone a thing, only they move it, even when it leaves the list it came from.
