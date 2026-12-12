### Fixed

- The closing-soon notice counts a closing date you set on a job's panel, as the dashboard does.
- A closing date such as 02/04/2027 on a posting in "Berlin, DE", "Pune, IN" or "Tel Aviv, IL" is read day first, as it is for "Berlin, Germany", rather than taking the country's code for a US state's.
- A posting's closing date is read after "Deadline:", "Closing:", "Applications close", "Apply before" and "Last date to apply", the ways UK and European boards often write it, so such a job shows **Apply by** and reaches **Closing soon**.
- A listing re-dated on SmartRecruiters, Recruitee, Teamtailor or Workable is counted as **Re-dated**, as one on Workday or Ashby already was. Before, a board there could move a listing's date forward unseen.
- A range of revenue, a budget or funding in a posting, such as "a territory worth $2,000,000 - $4,000,000 in annual revenue", is no longer taken for its pay ahead of the salary range that follows it. A range of a million dollars, euros or pounds a year or more isn't read as pay at all.
- Pay written with a currency code or a sign after the figures ("EUR 60,000 - 80,000", "90,000 - 110,000 EUR", "60.000 € - 80.000 €"), with a decimal comma ("€55.000,00 - €65.000,00"), with Swiss or French thousands ("CHF 120'000", "60 000 €"), or with a one-digit thousands figure ("€3.500 - €4.500 per month") is read, so `[pay] currency` and `min_pay` work on the German and Swiss boards that write it so. "€55.000,00 - €65.000,00" no longer loses its top.
- A period written before a range ("Monthly salary: $8,000 - $10,000", "Daily rate: $600 - $800") goes with it, so a month's or a day's pay is no longer read as a year's, or not at all.
- Lever pay in kronor, zloty, rand and other currencies with no sign of their own is read in that currency rather than as US dollars, and pay in a currency Pyrite doesn't know is left unread.
- Prospects' Pay column shows "€95.000 - €115.000" as €95k–€115k, not €95–€115, and reads pay written with a code or a sign after the figures the way the job's panel does.
- A job whose pay was stored as a range of revenue or funding shows the salary its posting gives instead, or no pay. A range in millions ("$50 - $100 million", "$10 - $20M ARR") is never read as pay.
