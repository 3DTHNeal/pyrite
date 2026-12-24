### Added

- **Worth a look** says when a draft claims more than a fact with a limit in it, and quotes both: "Holds the PMP" where your fact bank says "Studied for the PMP, but has not sat the exam". It never blocks (#870).
- **Worth a look** says when a draft claims what your facts list as unsupported in words no pattern matches: "Managed two firmware managers and owned the group's hiring" where they list "People management or hiring". It never blocks, and what a pattern blocks still blocks (#869).
- **Worth a look** says when a draft gives one employer what your record gives only to another, and names both: "At Lakeshore Instruments I led a team of 7 engineers" where that team was at Northbridge Robotics. It says too when a letter claims you've used the employer's own product and no source names it. Neither blocks (#751).

### Fixed

- A letter that names the job's own town, or plainly says you haven't used something the posting asks for, no longer costs another Claude call. The second still shows under **Worth a look** (#871).
- An answer may say "anywhere in the United States" or "an hour from" the job's own town. A blocked answer no longer suggests approving a word only the posting uses, and a question about pay is left to you (#872).
- Advice on a stretch that plainly says you haven't managed people is shown, even when it goes on to mention a team (#869).
- A true win no longer hides a false one in the same sentence. "Won Best Paper at IROS 2022 and the 2022 Robotics Hackathon" blocks where your record says you were the hackathon's runner-up, as the hackathon alone did (#840).
