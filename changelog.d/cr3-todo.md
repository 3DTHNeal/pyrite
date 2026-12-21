### Changed

- To do lists the week's interviews (**Upcoming**) and rounds just over (**How it went**) right under **Send**, above **Finish setup** and **Follow up**, and a round tomorrow above **Send** (#558).
- Once a draft exists, the **To do** badge counts what needs a decision now, and the setup items still to finish show as a dot beside it, with how many in its tooltip, rather than in the number. They're still listed under **Finish setup** (#559).

### Fixed

- While a Claude run is going, To do's **Judge** item stays where it was, saying when the run started and what it's doing now, rather than vanishing, and keyboard focus stays on it after **Run Claude now** rather than dropping to the page. Focus also stays on the same To do item whenever the list is drawn again (#551).
- A job's **Documents** shows its interview prep brief, folded under **Interview prep brief, written** and the day and time, rather than "written just now" with no brief to read, and an interview under **Upcoming** on To do opens the brief itself (#544).
- The field report says it's out of date once a job it names has moved on, such as a blocked draft that **Refresh resume** fixed, or once **Send first** on To do is another draft, which it names, and not only after you applied or passed (#547).
