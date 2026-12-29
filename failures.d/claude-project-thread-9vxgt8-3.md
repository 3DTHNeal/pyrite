### 2026-12-29 Asked in words the table didn't have

- **Symptom:** a receipt that also asks something of you was still left out when it asked with no "please", as in "click here to complete your application" or "let me know if you can work weekends". A review's own list of mails showed it, not the table in `mail_wordings.py`.
- **Cause:** the table was grown from the wordings first reported and their nearest neighbours, so its rules were fitted to "please" and "you need to".
- **Rule:** phrase family, not phrase. Write the family from the ways a thing is asked (told to, given so long to, told it isn't done, asked whether) before the first rule, and try it on whole mails it wasn't written from.

### 2026-12-29 Nothing and no answer sent as one

- **Symptom:** Undo of a press that had moved nothing took back what another window did since (found in review).
- **Cause:** the server answered null for "this moved nothing", and read null from the page as "take back the last, whichever".
- **Rule:** proposed, "None has one meaning": where a value can be absent and can be empty, each side says which it got.
