### 2026-12-23 A stale copy kept as what was sent

- **Symptom:** round 3's adversarial review (#670, #673): after a crash and an Undo, or an older database put back, I applied kept an older draft in `sent/` as what was sent, and said nothing.
- **Cause:** `sent/` was read as made by hand whenever the database had no record of it, and each finding got its own marker or clean-up instead of one rule for who made the copy.
- **Rule:** proposes **Sign what you make**: a file the code leaves for itself in a folder a person also uses carries a note of who made it, written before the file. Without that note it's the person's, so ask. With it, one rule settles every way the file and the database can disagree.
