### Fixed

- A stretch fit you haven't picked no longer takes one of the daily run's `tailor_per_day` places. The run used to count it and then leave it unwritten, so a few near the front of the line meant fewer drafts that morning, and enough of them could stop it writing any. `pyrite queue` and **Being tailored** leave them out of the line, under **Left to you**, and **Tailor these now** still writes them.
