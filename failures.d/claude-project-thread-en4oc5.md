### 2026-12-25 an action a user couldn't find

- **Symptom:** Dismiss for a possible reply was reported missing. It worked where it was, but To do, Interviewing and Offer had none, and in the job's panel it sat under up to 260 px of email text, off the screen on a phone.
- **Cause:** the action was added to the pages that show the email and not to every page that lists it, and no test held where it stands.
- **Rule:** proposed, **the action goes where the item is**: every list that asks for something has the control that settles it beside the item, on screen without scrolling, and a browser test measures that.

### 2026-12-25 a stricter rule let the common case through

- **Symptom:** after #845 a receipt needed a receipt's words in its text, and a common hiring system's receipts, whose words the rules don't list, all showed as possible replies.
- **Cause:** the wordings the change was held to had that subject with no text under it, never with the text such mail comes with.
- **Rule:** a phrase family needs whole real-shaped mails on both sides before a rule for it is tightened, not only loosened.

### 2026-12-25 a rule that hid what it couldn't read

- **Symptom:** review of the first fix found real answers read as receipts: any words under a "successfully applied" subject counted, a check settled mail an earlier one listed, from kept text that had lost its footer's lines, and Dismiss on one application took the same email off another it was about.
- **Cause:** each read "nothing we know" as "nothing there".
- **Rule:** hiding mail needs words that say it's a receipt. Where the rules can't tell, or don't have all the text, it's shown.
