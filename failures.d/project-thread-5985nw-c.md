### 2026-12-26 Replied worked out for itself which emails were settled

- **Symptom:** on a workspace seeded with mail, Replied's **So far** said "They got back to you" with no email in it, though the tests of that list passed.
- **Cause:** the page went by the order of the events' times to tell what a status had settled. Since a reply logged from an email bears the email's own time, it came before the line of the email it answered, and the tests gave every event one time.
- **Rule:** proposed: one question gets one function, on the server, and a page is told the answer rather than working it out from the timeline.
