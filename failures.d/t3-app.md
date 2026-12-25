### 2026-12-25 Two readers of a mail check, one meaning of "error"

- **Symptom:** a mail check that read some messages and was refused others came back as an error with its replies beside it, and both the notification and `pyrite inbox` stopped at the word "error". The next check found nothing new, so those replies were never announced.
- **Cause:** an error had meant that nothing was read, and when a check could fail partway its readers weren't listed.
- **Rule:** Old data, every reader. It holds for what a function returns as well as for what's stored.
