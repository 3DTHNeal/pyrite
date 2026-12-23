### Fixed

- After you put an older database back, a job you had already sent was listed to send again. To do, **Ready to send** and the job now say that Pyrite kept a copy to send, and on which day, so you don't apply twice. **I applied** then records that day, not today, as the day you applied.
- **Undo** of **I applied** takes the sent copies away only once the undo is saved. A crash or a full disk between the two could lose the only copy of what you sent.
- Picking **The copy in sent/** as what you sent no longer brings up **Changed after sending** at once. It shows only when a file in the folder changes after that.
- A draft blocked for its contact line says what's wrong with it in whole sentences. It read "It reads : if that's your contact line".
- **Add facts that fit** never offers a line of your fact bank that says it's confidential, under NDA, an internal name or figure, an estimate, or still to check. Lines that open with "Made" or "Held" aren't offered either, since many read wrong after "I".
- "42 s down to 9 s" and "2 TB of logs daily" are no longer warned about when your fact bank says "42 s to 9 s" and "2 TB per day of logs".
