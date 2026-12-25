### Fixed

- Changing a job's company or title takes its draft off Ready when the draft still has the old name or title. The job says which words are old, and Check again doesn't clear it: only changing the draft does. "Sr." and "Senior" count as one title, and a draft checked before this update is left as it was until it's next checked (#782).
- An answer to an application question no longer passes when it claims the employer's product or the job's skill as yours: "I ran contoso for years", "Why Contoso? I ran it for years" and "In my Kubernetes role I ran clusters" now block (#850).
- A true line no longer blocks for going on after an employer's short name, as in "I was the Principal Firmware Engineer at Ace Motion, and wrote conveyor software" for Ace Motion Corporation, and "at Ace Motion manufacturing spinoff" now blocks as another company (#899).
- "Won a silver medal in 2021, first at the 2022 hackathon" now blocks when your facts say runner-up in 2022. "Mentored the team that won" and "Hosted the hackathon awards" no longer block, since neither says you won, and "Kept data for 30 days" no longer warns when your facts give a 30-day retention (#734).
