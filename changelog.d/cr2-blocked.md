### Changed

- **A block for numbers or terms says which line they're on.** Under Documents, each number and term a finding lists, such as "Resume has numbers not in the fact bank: 12, 62304", shows the line of the draft it's on, with its line number, as an unsupported claim already quotes its line. `pyrite check` puts each one on its line too. A number is found by its value, so the 12 of a finding isn't the 2012 of a date. The verdict itself doesn't change (#531).
