### 2026-12-25 A board that gave Pyrite nothing was called working, three ways

- **Symptom:** a board whose every description was refused, one that had listed nothing for a month, and boards last read ten days before were all "Working" or "read in the last 3 days" (#758, #772, #821).
- **Cause:** the reader dropped each refused posting with `except Exception: pass`, and Sources, Companies to watch and the health report each worked out from the row for itself what "working" meant, by whether there was an error.
- **Rule:** Say it once, decide it once. Proposed: code that passes over a failure counts it where a person will see it, in the same change.
