### 2026-12-22 A record kept from a draft half written

- **Symptom:** round 2's adversarial review (#645): I applied, pressed while Claude rewrote a draft, kept a made-up line nothing had checked as what was sent, and a rewrite's verdict moved the sent job back to blocked.
- **Cause:** #616 gave the writers of a draft a hold, but the button that copies the draft for good didn't ask it, and the checks that build a draft didn't take it.
- **Rule:** extends the proposed **Hold before you read, look before you restore**: whatever keeps a copy for the record asks the same hold, in the transaction that records it, and a slow step reads the job again before it writes a verdict.
