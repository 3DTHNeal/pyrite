### Fixed

- A denial written with a curly apostrophe, as Word, Google Docs and a pasted letter write it, such as "I haven’t worked under ISO 26262", now denies as "I haven't" does, in a draft and in **Off limits › Test a sentence**, whatever your `[guard] disclaimers` say.
- A denial that praises with a contraction or an idiom is blocked as the claim it makes: "I can't count how many field failures I reproduced", "I haven't forgotten my ISO 26262 certification", "I don't regret", "I can't wait to", "I didn't expect to ... so often", "I'd be lying if I said I hadn't", "Who hasn't reproduced field failures?", "No problem reproducing", "Never had an issue", "Not green in", "Never doubted", "Never found safety certification hard" and "Never let my certification lapse".
- **Off limits › Test a sentence** reads a double negative as a draft's check does, so "Never had trouble with Spark in production" shows as a claim, not as a denial that passes.
- A title held at the company you're applying to, or at an employer your record doesn't have, is blocked when the employer opens a clause that says where you held it, as in "Acme Robotics, where I was Senior Firmware Engineer, taught me CAN" or "Globex Automation (where I worked as ...)", or before "had me as", as in "Acme Robotics had me as its Senior Firmware Engineer".

### Changed

- Ready drafts show as changed until they're checked again, because the assay's rules version moved to 9.
