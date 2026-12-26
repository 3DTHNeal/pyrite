### 2026-12-25 A step that stood in for another left nothing when it went

- **Symptom:** an interview round took the follow-up reminder's place on a job still waiting to hear, and taking the round off left the job with no reminder at all (#908).
- **Cause:** the round's step was written over the reminder, and clearing it set the step to nothing, not to what was there before.
- **Rule:** Proposed: a value set by the code over one that was there keeps the old one, and taking it off puts that back.
